import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:inbbi/features/auth/iclass_sync_cache.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('ETag, revision, 수집 시각 갱신, 경합 중 실제 revision을 캐시한다', () async {
    SharedPreferences.setMockInitialValues({});
    var manifestCalls = 0;
    var resourceCalls = 0;
    final client = MockClient((request) async {
      if (request.url.path.endsWith('/sync-manifest')) {
        manifestCalls++;
        if (manifestCalls == 1) {
          return _manifest('m1', 'r1', '2026-12-09T00:00:00Z');
        }
        if (manifestCalls == 2) {
          expect(request.headers['If-None-Match'], '"m1"');
          return _manifest('m2', 'r1', '2026-12-10T00:00:00Z');
        }
        if (manifestCalls == 3) {
          expect(request.headers['If-None-Match'], '"m2"');
          return _manifest('m3', 'r2', '2026-12-11T00:00:00Z');
        }
        if (manifestCalls == 4) {
          expect(request.headers['If-None-Match'], '"m3"');
          return _manifest('m4', 'r3', '2026-12-12T00:00:00Z');
        }
        expect(request.headers['If-None-Match'], '"m4"');
        return http.Response('', 304, headers: {'etag': '"m4"'});
      }
      resourceCalls++;
      return http.Response(
        '{"status":"ready","items":[{"title":"cached"}]}',
        200,
        headers: {'x-iclass-revision': resourceCalls == 1 ? 'r1' : 'r3'},
      );
    });
    final cache = IClassSyncCache(client: client);
    final args = {
      'baseUrl': Uri.parse('https://inbbi.test/'),
      'token': 'app-token',
      'key': 'courses',
    };

    final first = await cache.fetchResource(
      baseUrl: args['baseUrl'] as Uri,
      token: args['token'] as String,
      key: args['key'] as String,
    );
    expect(first.revision, 'r1');
    expect(first.body['collectedAt'], '2026-12-09T00:00:00Z');

    final timestampOnlyChange = await cache.fetchResource(
      baseUrl: args['baseUrl'] as Uri,
      token: args['token'] as String,
      key: args['key'] as String,
    );
    expect(timestampOnlyChange.revision, 'r1');
    expect(timestampOnlyChange.body['collectedAt'], '2026-12-10T00:00:00Z');
    expect(resourceCalls, 1);

    final racedResponse = await cache.fetchResource(
      baseUrl: args['baseUrl'] as Uri,
      token: args['token'] as String,
      key: args['key'] as String,
    );
    expect(racedResponse.revision, 'r3');
    expect(resourceCalls, 2);

    final reconciled = await cache.fetchResource(
      baseUrl: args['baseUrl'] as Uri,
      token: args['token'] as String,
      key: args['key'] as String,
    );
    expect(reconciled.revision, 'r3');
    expect(reconciled.body['collectedAt'], '2026-12-12T00:00:00Z');
    expect(resourceCalls, 2);

    final notModified = await cache.fetchResource(
      baseUrl: args['baseUrl'] as Uri,
      token: args['token'] as String,
      key: args['key'] as String,
    );
    expect(notModified.body['collectedAt'], '2026-12-12T00:00:00Z');
    expect(manifestCalls, 5);
    expect(resourceCalls, 2);
  });
}

http.Response _manifest(String etag, String revision, String collectedAt) =>
    http.Response(
      jsonEncode({
        'cacheScope': 'cache-test-scope',
        'resources': {
          'courses': {
            'path': '/api/v1/courses',
            'revision': revision,
            'status': 'ready',
            'collectedAt': collectedAt,
          },
        },
      }),
      200,
      headers: {'etag': '"$etag"'},
    );
