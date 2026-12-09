import 'dart:convert';

import 'package:http/http.dart' as http;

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
    final response = await http
        .get(
          baseUrl.resolve('api/v1/courses'),
          headers: {'Authorization': 'Bearer $token'},
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) {
      throw StateError('Courses HTTP ${response.statusCode}');
    }
    final body =
        jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    final courses = (body['items'] as List<dynamic>)
        .map((item) {
          final title = item['title'] as String;
          final progress = item['progress'] as num?;
          return Course(
            title: title,
            progress: progress != null && progress >= 0 && progress <= 100
                ? progress / 100
                : null,
          );
        })
        .toList(growable: false);
    return CourseList(body['status'] as String, courses);
  }
}
