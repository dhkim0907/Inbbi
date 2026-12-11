import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:inbbi/features/auth/iclass_sync_cache.dart';
import 'package:inbbi/features/course/course_progress_api.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('선택한 주의 강의 진행률과 강좌별 0%를 읽는다', () async {
    SharedPreferences.setMockInitialValues({});
    final api = CourseProgressApi(
      Uri.parse('https://inbbi.test/'),
      client: MockClient((request) async {
        expect(request.headers['Authorization'], 'Bearer app-token');
        if (request.url.path.endsWith('/sync-manifest')) {
          expect(request.url.queryParameters['weekStart'], '2026-09-28');
          return http.Response(
            jsonEncode({
              'cacheScope': 'scope-a',
              'resources': {
                'course-progress': {
                  'path': '/api/v1/course-progress?weekStart=2026-09-28',
                  'revision': 'rev-progress',
                  'status': 'ready',
                  'collectedAt': '2026-09-29T00:00:00Z',
                },
              },
            }),
            200,
            headers: {'etag': '"manifest"'},
          );
        }
        expect(
          request.url.toString(),
          'https://inbbi.test/api/v1/course-progress?weekStart=2026-09-28',
        );
        return http.Response(
          '''
{
  "status": "ready",
  "sourceStatus": {"assignments": "ready", "lectures": "ready"},
  "overall": {
    "lectures": {"total": 116, "completed": 111, "pending": 5, "unknown": 0,
                 "ratio": 0.9568965517241379}
  },
  "thisWeek": {
    "startDate": "2026-09-28",
    "endDateExclusive": "2026-10-05",
    "lectures": {"total": 15, "completed": 12, "pending": 3, "unknown": 0,
                 "ratio": 0.8},
    "byCourse": [
      {"courseId": "76140", "lectures": {"ratio": 1.0}},
      {"courseId": "76898", "lectures": {"ratio": 0.0}}
    ]
  }
}
''',
          200,
          headers: {'x-iclass-revision': 'rev-progress'},
        );
      }),
    );
    final progress = await api.fetch('app-token', weekStart: '2026-09-28');
    expect(progress.weeklyRatio, 0.8);
    expect(progress.weeklyLecturesByCourse, {'76140': 1.0, '76898': 0.0});
  });

  test('이번 주 강의와 과제의 확인된 건수로 진행률을 계산한다', () {
    final progress = CourseProgress.fromJson({
      'thisWeek': {
        'lectures': {'completed': 12, 'pending': 3, 'unknown': 4, 'ratio': 0.8},
        'assignments': {
          'completed': 1,
          'pending': 4,
          'unknown': 2,
          'ratio': 0.2,
        },
      },
    });

    expect(progress.weeklyRatio, 0.65);
  });

  test('미확인과 0%를 구분한다', () {
    final week = <String, dynamic>{
      'lectures': {'completed': 0, 'pending': 0, 'unknown': 3, 'ratio': null},
    };
    expect(CourseProgress.fromJson({'thisWeek': week}).weeklyRatio, isNull);

    week['assignments'] = {'completed': 0, 'pending': 2, 'ratio': 0.0};
    expect(CourseProgress.fromJson({'thisWeek': week}).weeklyRatio, 0.0);
  });
}
