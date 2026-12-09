import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:inbbi/features/auth/auth_scope.dart';
import 'package:inbbi/features/auth/auth_session_service.dart';
import 'package:inbbi/features/course/course_management_page.dart';
import 'package:inbbi/features/notification/notification_scope.dart';
import 'package:inbbi/features/notification/notification_service.dart';

import '../notification/notification_service_test.dart' show MemoryStorage;

class _TestSession extends AuthSessionService {
  _TestSession() : super(baseUrl: Uri.parse('http://localhost:8766/'));

  @override
  Future<String?> refreshIfNeeded() async => 'test-token';
}

void main() {
  for (final width in [390.0, 1280.0]) {
    testWidgets('수강 API 응답을 너비 $width에서 표시한다', (tester) async {
      await tester.binding.setSurfaceSize(Size(width, 900));
      addTearDown(() => tester.binding.setSurfaceSize(null));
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

          expect(find.text('웹 프로그래밍'), findsOneWidget);
          expect(find.text('40%'), findsOneWidget);
          expect(find.text('자료구조'), findsOneWidget);
          expect(find.text('진행률 미확인'), findsOneWidget);
        },
        () => MockClient((request) async {
          expect(request.method, 'GET');
          expect(request.url.path, '/api/v1/courses');
          expect(request.headers['Authorization'], 'Bearer test-token');
          return http.Response.bytes(
            utf8.encode(
              jsonEncode({
                'status': 'ready',
                'items': [
                  {'title': '웹 프로그래밍', 'progress': 40},
                  {'title': '자료구조', 'progress': null},
                ],
              }),
            ),
            200,
          );
        }),
      );
    });
  }

  testWidgets('정상 응답의 빈 목록은 진행률 미확인과 구분한다', (tester) async {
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
      () => MockClient(
        (_) async => http.Response('{"status":"ready","items":[]}', 200),
      ),
    );
  });
}
