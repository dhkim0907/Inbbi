import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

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
  const CourseApi(this.baseUrl);

  final Uri baseUrl;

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
      return await CourseProgressApi(baseUrl).fetch(token);
    } catch (_) {
      return null;
    }
  }

  Future<Map<String, dynamic>> _fetchList(String token) async {
    final response = await http
        .get(
          baseUrl.resolve('api/v1/courses'),
          headers: {'Authorization': 'Bearer $token'},
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) {
      throw StateError('Courses HTTP ${response.statusCode}');
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }
}
