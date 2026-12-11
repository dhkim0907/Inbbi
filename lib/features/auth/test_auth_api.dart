import 'dart:convert';

import 'package:http/http.dart' as http;

import 'auth_http_client.dart';
import 'iclass_sync_cache.dart';
import 'learning_profile.dart';

class AuthTokens {
  const AuthTokens({
    required this.accessToken,
    required this.expiresIn,
    this.refreshToken,
  });

  final String accessToken;
  final int expiresIn;
  final String? refreshToken;
}

class TestAuthApi {
  TestAuthApi(this.baseUrl, {http.Client? client, IClassSyncCache? syncCache})
    : _client = client ?? authHttpClient(),
      _syncCache =
          syncCache ??
          (client == null
              ? IClassSyncCache.instance
              : IClassSyncCache(client: client));

  final Uri baseUrl;
  final http.Client _client;
  final IClassSyncCache _syncCache;

  Future<LearningProfile?> fetchProfile(String accessToken) async {
    try {
      final result = await _syncCache.fetchResource(
        baseUrl: baseUrl,
        token: accessToken,
        key: 'learning-profile',
      );
      return LearningProfile.fromJson(result.body);
    } on IClassSyncAuthRequired {
      rethrow;
    } catch (_) {
      throw const AuthException('프로필을 불러오지 못했어요.');
    }
  }

  Future<AuthTokens> login(String loginId, String password) async {
    final response = await _client
        .post(
          baseUrl.resolve('api/v1/auth/login'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({'loginId': loginId, 'password': password}),
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) {
      throw _loginFailure(response);
    }
    return _parseTokens(response);
  }

  AuthException _loginFailure(http.Response response) {
    Object? code;
    try {
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data is Map<String, dynamic>) code = data['code'];
    } on FormatException {
      // 이전 서버 또는 프록시는 JSON 본문 없이 HTTP 상태만 보낼 수 있다.
    }
    if (code == null && response.statusCode == 401) {
      code = 'invalid_credentials';
    }

    return AuthException(switch (code) {
      'invalid_input' => '아이디와 비밀번호 입력을 확인해 주세요.',
      'invalid_credentials' => '아이디 또는 비밀번호를 확인해 주세요.',
      'forbidden' => '이 접속 환경에서는 로그인할 수 없어요.',
      'additional_auth_required' => 'I-Class에서 추가 인증을 완료해 주세요.',
      'busy' => '잠시 후 다시 로그인해 주세요.',
      'indeterminate' => '로그인 결과를 확인하지 못했어요. 다시 시도해 주세요.',
      'unavailable' => '지금은 로그인 서비스를 이용할 수 없어요. 잠시 후 다시 시도해 주세요.',
      _ => '로그인 서버에 연결하지 못했어요.',
    });
  }

  Future<AuthTokens> refresh(String? refreshToken) async {
    final response = await _client
        .post(
          baseUrl.resolve('api/v1/auth/refresh'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode(
            refreshToken == null
                ? <String, String>{}
                : {'refreshToken': refreshToken},
          ),
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) {
      throw const AuthException('로그인 세션이 만료되었어요.');
    }
    return _parseTokens(response);
  }

  Future<void> logout(String? refreshToken) async {
    await _client
        .post(
          baseUrl.resolve('api/v1/auth/logout'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode(
            refreshToken == null
                ? <String, String>{}
                : {'refreshToken': refreshToken},
          ),
        )
        .timeout(const Duration(seconds: 15));
  }

  AuthTokens _parseTokens(http.Response response) {
    if (response.statusCode != 200) {
      throw const AuthException('로그인 서버에 연결하지 못했어요.');
    }
    try {
      final data = jsonDecode(response.body) as Map<String, dynamic>;
      final access = data['accessToken'];
      final refresh = data['refreshToken'];
      final expiresIn = data['expiresIn'];
      if (access is! String ||
          access.isEmpty ||
          expiresIn is! int ||
          expiresIn <= 0 ||
          (refresh != null && (refresh is! String || refresh.isEmpty))) {
        throw const FormatException();
      }
      return AuthTokens(
        accessToken: access,
        expiresIn: expiresIn,
        refreshToken: refresh as String?,
      );
    } on FormatException {
      throw const AuthException('로그인 응답이 올바르지 않아요.');
    } on TypeError {
      throw const AuthException('로그인 응답이 올바르지 않아요.');
    }
  }
}

class AuthException implements Exception {
  const AuthException(this.message);
  final String message;
}
