import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:inbbi/features/auth/auth_session_service.dart';
import 'package:inbbi/features/auth/firebase_session_link.dart';
import 'package:inbbi/features/auth/refresh_token_store.dart';
import 'package:inbbi/features/auth/test_auth_api.dart';

class _Store implements RefreshTokenStore {
  String? token;

  @override
  Future<String?> read() async => token;

  @override
  Future<void> write(String token) async => this.token = token;

  @override
  Future<void> clear() async => token = null;
}

class _Firebase implements FirebaseSessionLink {
  final calls = <String>[];
  Future<void> Function()? beforeSignIn;
  bool failNext = false;

  @override
  Future<void> signIn(String appAccessToken) async {
    calls.add('signIn $appAccessToken');
    await beforeSignIn?.call();
    if (failNext) {
      failNext = false;
      throw StateError('unavailable');
    }
  }

  @override
  Future<void> signOut() async => calls.add('signOut');
}

AuthSessionService _session(
  _Store store,
  _Firebase firebase, {
  bool rejectLogin = false,
}) {
  final api = TestAuthApi(
    Uri.parse('https://session.example/'),
    client: MockClient((request) async {
      final endpoint = request.url.pathSegments.last;
      if (endpoint == 'logout') return http.Response('', 204);
      if (endpoint == 'login' && rejectLogin) return http.Response('{}', 401);
      return http.Response(
        jsonEncode({
          'accessToken': 'access-$endpoint',
          'refreshToken': 'refresh-$endpoint',
          'expiresIn': 3600,
        }),
        200,
      );
    }),
  );
  return AuthSessionService(
    baseUrl: null,
    api: api,
    store: store,
    firebase: firebase,
  );
}

void main() {
  test('exchanges only the app bearer and reads the custom token', () async {
    final api = FirebaseCustomTokenApi(
      Uri.parse('https://functions.example/api/'),
      client: MockClient((request) async {
        expect(request.method, 'POST');
        expect(request.url.path, '/api/api/v1/auth/firebase/token');
        expect(request.headers['Authorization'], 'Bearer app-access');
        expect(request.body, isEmpty);
        expect(request.followRedirects, isFalse);
        return http.Response('{"customToken":"firebase-custom"}', 200);
      }),
    );
    expect(await api.exchange('app-access'), 'firebase-custom');
  });

  test('Firebase follows I-Class login, restoration and logout', () async {
    final store = _Store();
    final firebase = _Firebase();
    await _session(store, firebase).login('student', 'password');
    final restarted = _session(store, firebase);
    expect(await restarted.restore(), 'access-refresh');
    await restarted.logout();
    expect(firebase.calls, [
      'signIn access-login',
      'signIn access-refresh',
      'signOut',
    ]);
    expect(store.token, isNull);
  });

  test('a rejected school login never reaches Firebase', () async {
    final firebase = _Firebase();
    final session = _session(_Store(), firebase, rejectLogin: true);
    await expectLater(
      session.login('student', 'wrong'),
      throwsA(isA<AuthException>()),
    );
    expect(firebase.calls, isEmpty);
  });

  test('an expired app session signs out a cached Firebase user', () async {
    final store = _Store()..token = 'expired';
    final firebase = _Firebase();
    final api = TestAuthApi(
      Uri.parse('https://session.example/'),
      client: MockClient((_) async => http.Response('{}', 401)),
    );
    final session = AuthSessionService(
      baseUrl: null,
      api: api,
      store: store,
      firebase: firebase,
    );
    expect(await session.restore(), isNull);
    expect(firebase.calls, ['signOut']);
    expect(store.token, isNull);
  });

  test(
    'a Firebase failure keeps I-Class active and retries only until linked',
    () async {
      final firebase = _Firebase()..failNext = true;
      final session = _session(_Store(), firebase);
      expect(await session.login('student', 'password'), 'access-login');
      expect(await session.refreshIfNeeded(), 'access-login');
      expect(await session.refreshIfNeeded(), 'access-login');
      expect(firebase.calls, ['signIn access-login', 'signIn access-login']);
    },
  );

  test('logout clears Firebase even when a sign-in was in progress', () async {
    final pending = Completer<void>();
    final reachedFirebase = Completer<void>();
    final firebase = _Firebase()
      ..beforeSignIn = () {
        reachedFirebase.complete();
        return pending.future;
      };
    final session = _session(_Store(), firebase);
    final login = session.login('student', 'password');
    await reachedFirebase.future;
    final logout = session.logout();
    pending.complete();
    await Future.wait([login, logout]);
    expect(firebase.calls, ['signIn access-login', 'signOut']);
    expect(session.accessToken, isNull);
  });
}
