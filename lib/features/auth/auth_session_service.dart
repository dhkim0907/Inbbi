import 'package:flutter/foundation.dart';

import 'firebase_session_link.dart';
import 'iclass_sync_cache.dart';
import 'learning_profile.dart';
import 'refresh_token_store.dart';
import 'test_auth_api.dart';

class AuthSessionService {
  AuthSessionService({
    required this.baseUrl,
    TestAuthApi? api,
    RefreshTokenStore? store,
    this.firebase,
  }) : _api = api ?? (baseUrl == null ? null : TestAuthApi(baseUrl)),
       _store = store ?? createRefreshTokenStore() {
    IClassSyncCache.instance.onUnauthorized = _handleUnauthorized;
  }

  final Uri? baseUrl;
  final TestAuthApi? _api;
  final RefreshTokenStore _store;
  final FirebaseSessionLink? firebase;
  String? accessToken;
  DateTime? _expiresAt;
  Future<String?>? _refreshing;
  Future<void> _operation = Future<void>.value();
  bool _firebaseLinked = false;

  Future<T> _serialize<T>(Future<T> Function() action) {
    final result = _operation.then((_) => action());
    _operation = result.then<void>(
      (_) {},
      onError: (Object _, StackTrace _) {},
    );
    return result;
  }

  Future<void> _linkFirebase(String token) async {
    final firebase = this.firebase;
    if (firebase == null || _firebaseLinked) return;
    try {
      await firebase.signIn(token);
      _firebaseLinked = true;
    } catch (_) {
      // Keep the I-Class session available and retry on the next session check.
    }
  }

  Future<void> _unlinkFirebase() async {
    _firebaseLinked = false;
    try {
      await firebase?.signOut();
    } catch (_) {
      // Do not prevent the I-Class session from being cleared.
    }
  }

  Future<void> _handleUnauthorized() => _serialize(() async {
    accessToken = null;
    _expiresAt = null;
    await _store.clear();
    await _unlinkFirebase();
  });

  Future<String?> login(String loginId, String password) =>
      _serialize(() async {
        final api = _api;
        if (api == null) {
          // 서버 미설정 시에는 서버 인증 없이 앱에 진입한다.
          return null;
        }
        final tokens = await api.login(loginId, password);
        await IClassSyncCache.instance.clear();
        if (tokens.refreshToken != null) {
          await _store.write(tokens.refreshToken!);
        }
        accessToken = tokens.accessToken;
        _expiresAt = DateTime.now().add(Duration(seconds: tokens.expiresIn));
        _firebaseLinked = false;
        await _linkFirebase(tokens.accessToken);
        return tokens.accessToken;
      });

  Future<String?> restore() =>
      _refreshing ??= _serialize(_restoreOnce).whenComplete(() {
        _refreshing = null;
      });

  Future<String?> _restoreOnce() async {
    final api = _api;
    if (api == null) return null;
    final saved = await _store.read();
    if (!kIsWeb && saved == null) {
      await IClassSyncCache.instance.clear();
      await _unlinkFirebase();
      return null;
    }
    try {
      final tokens = await api.refresh(saved);
      if (tokens.refreshToken != null) {
        await _store.write(tokens.refreshToken!);
      }
      accessToken = tokens.accessToken;
      _expiresAt = DateTime.now().add(Duration(seconds: tokens.expiresIn));
      await _linkFirebase(tokens.accessToken);
      return tokens.accessToken;
    } on AuthException {
      await _store.clear();
      await IClassSyncCache.instance.clear();
      accessToken = null;
      _expiresAt = null;
      await _unlinkFirebase();
      return null;
    }
  }

  Future<String?> refreshIfNeeded() async {
    final token = accessToken;
    if (token == null) return null;
    final expiresAt = _expiresAt;
    if (expiresAt != null &&
        DateTime.now().isBefore(
          expiresAt.subtract(const Duration(minutes: 5)),
        )) {
      if (firebase == null || _firebaseLinked) return token;
      return _serialize(() async {
        final current = accessToken;
        if (current != null) await _linkFirebase(current);
        return current;
      });
    }
    return restore();
  }

  Future<LearningProfile?> fetchProfile() async {
    final token = await refreshIfNeeded();
    if (token == null) return null;
    return _api?.fetchProfile(token);
  }

  Future<void> logout() => _serialize(() async {
    try {
      final saved = await _store.read();
      await _api?.logout(saved);
    } finally {
      accessToken = null;
      _expiresAt = null;
      try {
        await _store.clear();
      } finally {
        try {
          await IClassSyncCache.instance.clear();
        } finally {
          await _unlinkFirebase();
        }
      }
    }
  });
}
