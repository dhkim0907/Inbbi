import 'dart:convert';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../../core/firebase/firebase_app.dart';

abstract interface class FirebaseSessionLink {
  Future<void> signIn(String appAccessToken);
  Future<void> signOut();
}

class FirebaseCustomTokenApi {
  FirebaseCustomTokenApi(this.baseUrl, {http.Client? client})
    : _client = client ?? http.Client();

  final Uri baseUrl;
  final http.Client _client;

  Future<String> exchange(String appAccessToken) async {
    final request =
        http.Request('POST', baseUrl.resolve('api/v1/auth/firebase/token'))
          ..followRedirects = false
          ..headers['Authorization'] = 'Bearer $appAccessToken';
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 10));
    if (response.statusCode == 200) {
      final payload = jsonDecode(response.body);
      if (payload is Map<String, dynamic>) {
        final token = payload['customToken'];
        if (token is String && token.isNotEmpty) return token;
      }
    }
    throw const FormatException('Invalid Firebase token exchange response');
  }
}

class FirebaseAuthSessionLink implements FirebaseSessionLink {
  FirebaseAuthSessionLink({
    required this.api,
    required this.options,
    this.emulatorHost = '',
  });

  final FirebaseCustomTokenApi api;
  final FirebaseOptions options;
  final String emulatorHost;
  FirebaseAuth? _auth;

  Future<FirebaseAuth> _initializeAuth() async {
    if (_auth case final auth?) return auth;
    if (emulatorHost.isNotEmpty &&
        (!kDebugMode || !options.projectId.startsWith('demo-'))) {
      throw StateError('Firebase Auth emulator requires a debug demo project');
    }
    if (emulatorHost.isNotEmpty && kIsWeb && Uri.base.host != 'localhost') {
      throw StateError(
        'FlutterFire web restores the Auth emulator on localhost',
      );
    }
    final app = await initializeInbbiFirebase(options);
    final auth = FirebaseAuth.instanceFor(app: app);
    if (emulatorHost.isNotEmpty) {
      await auth.useAuthEmulator(emulatorHost, 9099);
    }
    if (kIsWeb) await auth.setPersistence(Persistence.NONE);
    return _auth = auth;
  }

  @override
  Future<void> signIn(String appAccessToken) async {
    final auth = await _initializeAuth();
    await auth.signOut();
    final customToken = await api.exchange(appAccessToken);
    await auth.signInWithCustomToken(customToken);
  }

  @override
  Future<void> signOut() async {
    final auth = await _initializeAuth();
    await auth.signOut();
  }
}
