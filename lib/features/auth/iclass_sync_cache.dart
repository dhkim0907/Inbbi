import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class IClassSyncResponse {
  const IClassSyncResponse(this.body, this.revision);

  final Map<String, dynamic> body;
  final String revision;
}

/// Authenticated cache for the server's I-Class sync manifest and resources.
class IClassSyncCache {
  IClassSyncCache({this.client});

  static final IClassSyncCache instance = IClassSyncCache();
  static const _prefix = 'iclass_sync_v1_';
  static const _manifestPrefix = '${_prefix}manifest_';
  static const _etagPrefix = '${_prefix}etag_';
  static const _scopeKey = '${_prefix}scope';

  final http.Client? client;
  Future<Map<String, dynamic>>? _manifestRequest;
  String? _requestKey;
  int _cacheEpoch = 0;
  Future<void> Function()? onUnauthorized;

  Future<IClassSyncResponse> fetchResource({
    required Uri baseUrl,
    required String token,
    required String key,
    String? path,
    String? weekStart,
  }) async {
    final epoch = _cacheEpoch;
    final manifest = await _fetchManifest(baseUrl, token, weekStart: weekStart);
    _ensureEpoch(epoch);
    final raw = manifest['resources']?[key];
    if (raw is! Map<String, dynamic>) {
      throw FormatException('Missing I-Class resource: $key');
    }
    final resourcePath = path ?? raw['path'];
    final revision = raw['revision'];
    if (resourcePath is! String || revision is! String) {
      throw FormatException('Invalid I-Class resource: $key');
    }
    final scope = manifest['cacheScope'];
    if (scope is! String || scope.isEmpty) {
      throw const FormatException('Invalid I-Class cache scope');
    }
    final preferences = await SharedPreferences.getInstance();
    final knownScope = preferences.getString(_scopeKey);
    if (knownScope != scope) {
      await _clearResourceEntries(preferences);
      await preferences.setString(_scopeKey, scope);
    }
    final cacheKey = _resourceKey(scope, resourcePath);
    final cachedRevision = preferences.getString('${cacheKey}_revision');
    final cachedBody = preferences.getString('${cacheKey}_body');
    if (cachedRevision == revision && cachedBody != null) {
      final body = jsonDecode(cachedBody) as Map<String, dynamic>;
      if (raw['status'] is String) body['status'] = raw['status'];
      body['collectedAt'] = raw['collectedAt'];
      _ensureEpoch(epoch);
      return IClassSyncResponse(body, revision);
    }

    final response = await _get(
      baseUrl.resolve(resourcePath),
      headers: _headers(token),
    ).timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) {
      await onUnauthorized?.call();
      await clear();
      throw const IClassSyncAuthRequired();
    }
    if (response.statusCode != 200) {
      throw StateError('I-Class resource HTTP ${response.statusCode}');
    }
    final actualRevision = response.headers['x-iclass-revision'];
    if (actualRevision == null || actualRevision.isEmpty) {
      throw const FormatException('Missing X-IClass-Revision');
    }
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body is! Map<String, dynamic>) {
      throw const FormatException('Invalid I-Class resource body');
    }
    if (raw['status'] is String) body['status'] = raw['status'];
    body['collectedAt'] = raw['collectedAt'];
    _ensureEpoch(epoch);
    await preferences.setString('${cacheKey}_body', jsonEncode(body));
    await preferences.setString('${cacheKey}_revision', actualRevision);
    return IClassSyncResponse(body, actualRevision);
  }

  Future<Map<String, dynamic>> _fetchManifest(
    Uri baseUrl,
    String token, {
    String? weekStart,
  }) {
    final requestKey = '$baseUrl|$token|${weekStart ?? ''}';
    if (_manifestRequest != null && _requestKey == requestKey) {
      return _manifestRequest!;
    }
    _requestKey = requestKey;
    final request = _loadManifest(baseUrl, token, weekStart: weekStart);
    _manifestRequest = request;
    return request.whenComplete(() {
      if (identical(_manifestRequest, request)) _manifestRequest = null;
    });
  }

  Future<Map<String, dynamic>> _loadManifest(
    Uri baseUrl,
    String token, {
    String? weekStart,
  }) async {
    final preferences = await SharedPreferences.getInstance();
    final queryKey = weekStart ?? 'current';
    final manifestKey = '$_manifestPrefix$queryKey';
    final etagKey = '$_etagPrefix$queryKey';
    final storedBody = preferences.getString(manifestKey);
    final etag = preferences.getString(etagKey);
    final headers = _headers(token);
    if (storedBody != null && etag != null) headers['If-None-Match'] = etag;
    final endpoint = baseUrl.resolve('api/v1/iclass/sync-manifest');
    final uri = weekStart == null
        ? endpoint
        : endpoint.replace(queryParameters: {'weekStart': weekStart});
    var response = await _get(
      uri,
      headers: headers,
    ).timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) {
      await onUnauthorized?.call();
      await clear();
      throw const IClassSyncAuthRequired();
    }
    if (response.statusCode == 304) {
      if (storedBody != null) {
        return jsonDecode(storedBody) as Map<String, dynamic>;
      }
      response = await _get(
        uri,
        headers: _headers(token),
      ).timeout(const Duration(seconds: 15));
    }
    if (response.statusCode != 200) {
      throw StateError('I-Class sync manifest HTTP ${response.statusCode}');
    }
    final manifest = jsonDecode(utf8.decode(response.bodyBytes));
    if (manifest is! Map<String, dynamic> ||
        manifest['cacheScope'] is! String ||
        manifest['resources'] is! Map<String, dynamic>) {
      throw const FormatException('Invalid I-Class sync manifest');
    }
    await preferences.setString(manifestKey, jsonEncode(manifest));
    final newEtag = response.headers['etag'];
    if (newEtag != null) await preferences.setString(etagKey, newEtag);
    return manifest;
  }

  Future<void> clear() async {
    _cacheEpoch++;
    final preferences = await SharedPreferences.getInstance();
    await _clearResourceEntries(preferences);
    for (final key in preferences.getKeys().where(
      (key) => key.startsWith(_manifestPrefix) || key.startsWith(_etagPrefix),
    )) {
      await preferences.remove(key);
    }
    await preferences.remove(_scopeKey);
    _manifestRequest = null;
    _requestKey = null;
  }

  static Map<String, String> _headers(String token) => {
    'Authorization': 'Bearer $token',
  };

  void _ensureEpoch(int epoch) {
    if (epoch != _cacheEpoch) throw const IClassSyncAuthRequired();
  }

  Future<http.Response> _get(Uri uri, {required Map<String, String> headers}) =>
      client?.get(uri, headers: headers) ?? http.get(uri, headers: headers);

  static String _resourceKey(String scope, String path) =>
      '$_prefix${base64Url.encode(utf8.encode('$scope:$path'))}';

  static Future<void> _clearResourceEntries(
    SharedPreferences preferences,
  ) async {
    for (final key in preferences.getKeys().where(
      (key) =>
          key.startsWith(_prefix) &&
          !key.startsWith(_manifestPrefix) &&
          !key.startsWith(_etagPrefix) &&
          key != _scopeKey,
    )) {
      await preferences.remove(key);
    }
  }
}

class IClassSyncAuthRequired implements Exception {
  const IClassSyncAuthRequired();
}
