import 'dart:convert';

import 'package:http/http.dart' as http;

class CourseProgress {
  CourseProgress.fromJson(Map<String, dynamic> json)
    : weeklyLecturesByCourse = {
        for (final course
            in (json['thisWeek']?['byCourse'] as List? ?? const [])
                .whereType<Map<String, dynamic>>())
          if (course['courseId'] is String)
            course['courseId'] as String: _ProgressCount.fromJson(
              course['lectures'],
            ).ratio,
      },
      overallLectureRatio = _ProgressCount._readRatio(
        json['overall']?['lectures']?['ratio'],
      ),
      overallAssignmentRatio = _ProgressCount._readRatio(
        json['overall']?['assignments']?['ratio'],
      ),
      _lectures = _ProgressCount.fromJson(json['thisWeek']?['lectures']),
      _assignments = _ProgressCount.fromJson(json['thisWeek']?['assignments']);

  final Map<String, double?> weeklyLecturesByCourse;
  final double? overallLectureRatio;
  final double? overallAssignmentRatio;
  final _ProgressCount _lectures;
  final _ProgressCount _assignments;

  double? get weeklyRatio {
    if (_assignments.ratio == null) return _lectures.ratio;
    if (_lectures.ratio == null) return _assignments.ratio;

    final completed = _lectures.completed + _assignments.completed;
    final known = _lectures.known + _assignments.known;
    return known == 0 ? null : completed / known;
  }
}

class _ProgressCount {
  _ProgressCount.fromJson(Map<String, dynamic>? json)
    : ratio = _readRatio(json?['ratio']),
      completed = json?['completed'] as int? ?? 0,
      pending = json?['pending'] as int? ?? 0;

  final double? ratio;
  final int completed;
  final int pending;

  int get known => completed + pending;

  static double? _readRatio(Object? value) =>
      value is num && value >= 0 && value <= 1 ? value.toDouble() : null;
}

class CourseProgressApi {
  const CourseProgressApi(this.baseUrl);

  final Uri baseUrl;

  Future<CourseProgress> fetch(String token, {String? weekStart}) async {
    final endpoint = baseUrl.resolve('api/v1/course-progress');
    final uri = weekStart == null
        ? endpoint
        : endpoint.replace(queryParameters: {'weekStart': weekStart});
    final response = await http
        .get(uri, headers: {'Authorization': 'Bearer $token'})
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) {
      throw StateError('Course progress HTTP ${response.statusCode}');
    }
    final body =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    return CourseProgress.fromJson(body);
  }
}
