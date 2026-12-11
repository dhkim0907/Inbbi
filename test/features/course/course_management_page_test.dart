import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:inbbi/features/auth/auth_scope.dart';
import 'package:inbbi/features/auth/auth_session_service.dart';
import 'package:inbbi/features/auth/learning_profile.dart';
import 'package:inbbi/features/course/course_management_page.dart';
import 'package:inbbi/features/notification/notification_scope.dart';
import 'package:inbbi/features/notification/notification_service.dart';

import '../notification/notification_service_test.dart' show MemoryStorage;

class _TestSession extends AuthSessionService {
  _TestSession() : super(baseUrl: Uri.parse('http://localhost:8766/'));

  @override
  Future<String?> refreshIfNeeded() async => 'test-token';

  @override
  Future<LearningProfile?> fetchProfile() async =>
      const LearningProfile(displayName: '김도현');
}

void main() {
  for (final width in [390.0, 1280.0]) {
    testWidgets('수강 API 응답을 너비 $width에서 표시한다', (tester) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({});
      final notifications = NotificationService(MemoryStorage());
      addTearDown(notifications.dispose);
      final session = _TestSession();
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            AuthScope(
              service: session,
              child: NotificationScope(
                service: notifications,
                child: const MaterialApp(home: CourseManagementPage()),
              ),
            ),
          );
          await tester.pumpAndSettle();

          expect(find.text('염가영 · 동기화됨'), findsNothing);
          expect(
            find.text('김도현 · 동기화됨'),
            width == 1280 ? findsOneWidget : findsNothing,
          );
          expect(find.text('웹 프로그래밍'), findsOneWidget);
          expect(find.text('80%'), findsOneWidget);
          expect(find.text('자료구조'), findsOneWidget);
          expect(find.text('50%'), findsOneWidget);
          expect(find.text('진행률 미확인'), findsOneWidget);
          expect(find.text('0%'), findsOneWidget);
        },
        () => MockClient((request) async {
          expect(request.method, 'GET');
          expect(request.headers['Authorization'], 'Bearer test-token');
          if (request.url.path == '/api/v1/iclass/sync-manifest') {
            return http.Response(
              jsonEncode({
                'cacheScope': 'course-test-scope',
                'resources': {
                  'course-progress': {
                    'path': '/api/v1/course-progress?weekStart=2026-12-07',
                    'revision': 'course-progress-revision',
                    'status': 'ready',
                    'collectedAt': '2026-12-09T00:00:00Z',
                  },
                  'courses': {
                    'path': '/api/v1/courses',
                    'revision': 'courses-revision',
                    'status': 'ready',
                    'collectedAt': '2026-12-09T00:00:00Z',
                  },
                },
              }),
              200,
              headers: {'etag': '"course-manifest"'},
            );
          }
          if (request.url.path == '/api/v1/course-progress') {
            expect(request.url.queryParameters['weekStart'], '2026-12-07');
            return http.Response(
              jsonEncode({
                'thisWeek': {
                  'byCourse': [
                    {
                      'courseId': '2',
                      'lectures': {'ratio': null},
                    },
                    {
                      'courseId': '1',
                      'lectures': {'ratio': 0.8},
                    },
                  ],
                },
              }),
              200,
              headers: {'x-iclass-revision': 'course-progress-revision'},
            );
          }
          expect(request.url.path, '/api/v1/courses');
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({
                'status': 'ready',
                'items': [
                  {'id': '1', 'title': '웹 프로그래밍', 'progress': 40},
                  {'id': '2', 'title': '자료구조', 'progress': 50},
                  {'id': '3', 'title': '운영체제', 'progress': null},
                  {'id': '4', 'title': '알고리즘', 'progress': 0},
                ],
              }),
            ),
            200,
            headers: {'x-iclass-revision': 'courses-revision'},
          );
        }),
      );
    });
  }

  testWidgets('정상 응답의 빈 목록은 진행률 미확인과 구분한다', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final notifications = NotificationService(MemoryStorage());
    addTearDown(notifications.dispose);
    await http.runWithClient(
      () async {
        await tester.pumpWidget(
          AuthScope(
            service: _TestSession(),
            child: NotificationScope(
              service: notifications,
              child: const MaterialApp(home: CourseManagementPage()),
            ),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.text('표시할 강의가 없어요.'), findsOneWidget);
        expect(find.text('진행률 미확인'), findsNothing);
      },
      () => MockClient((request) async {
        if (request.url.path == '/api/v1/iclass/sync-manifest') {
          return http.Response(
            jsonEncode({
              'cacheScope': 'empty-course-test-scope',
              'resources': {
                'courses': {
                  'path': '/api/v1/courses',
                  'revision': 'empty-courses-revision',
                  'status': 'ready',
                  'collectedAt': '2026-12-09T00:00:00Z',
                },
                'course-progress': {
                  'path': '/api/v1/course-progress?weekStart=2026-12-07',
                  'revision': 'empty-progress-revision',
                  'status': 'ready',
                  'collectedAt': '2026-12-09T00:00:00Z',
                },
              },
            }),
            200,
            headers: {'etag': '"empty-course-manifest"'},
          );
        }
        if (request.url.path == '/api/v1/courses') {
          return http.Response(
            '{"status":"ready","items":[]}',
            200,
            headers: {'x-iclass-revision': 'empty-courses-revision'},
          );
        }
        return http.Response(
          '{"thisWeek":{}}',
          200,
          headers: {'x-iclass-revision': 'empty-progress-revision'},
        );
      }),
    );
  });
}
