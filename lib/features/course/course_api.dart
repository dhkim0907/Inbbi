import 'package:http/http.dart' as http;

import '../auth/iclass_sync_cache.dart';
import 'course_progress_api.dart';

class Course {
  const Course({required this.title, required this.progress});

  final String title;
  final double? progress;
}

class CourseList {
  const CourseList(this.status, this.courses);

  final String status;
  final List<Course> courses;
}

class CourseApi {
  CourseApi(this.baseUrl, {IClassSyncCache? syncCache, http.Client? client})
    : _syncCache =
          syncCache ??
          (client == null
              ? IClassSyncCache.instance
              : IClassSyncCache(client: client));

  final Uri baseUrl;
  final IClassSyncCache _syncCache;

  Future<CourseList> fetch(String token) async {
    final (body, progress) = await (
      _fetchList(token),
      _fetchProgress(token),
    ).wait;
    final courses = (body['items'] as List<dynamic>)
        .map((item) {
          final cumulativePercent = item['progress'];
          final cumulativeRatio =
              cumulativePercent is num &&
                  cumulativePercent >= 0 &&
                  cumulativePercent <= 100
              ? cumulativePercent / 100
              : null;
          return Course(
            title: item['title'] as String,
            progress:
                progress?.weeklyLecturesByCourse[item['id']] ?? cumulativeRatio,
          );
        })
        .toList(growable: false);
    return CourseList(body['status'] as String, courses);
  }

  Future<CourseProgress?> _fetchProgress(String token) async {
    try {
      return await CourseProgressApi(
        baseUrl,
        syncCache: _syncCache,
      ).fetch(token);
    } catch (_) {
      return null;
    }
  }

  Future<Map<String, dynamic>> _fetchList(String token) async {
    final result = await _syncCache.fetchResource(
      baseUrl: baseUrl,
      token: token,
      key: 'courses',
    );
    return result.body;
  }
}
