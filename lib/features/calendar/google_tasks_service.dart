import 'dart:convert';

import 'package:http/http.dart' as http;

import 'calendar_event.dart';

enum GoogleTasksFailure { authorization, permission, save }

class GoogleTasksException implements Exception {
  const GoogleTasksException(this.failure);

  final GoogleTasksFailure failure;
}

abstract interface class GoogleTasksService {
  Future<List<CalendarEvent>> fetchMonth(DateTime month);
  Future<CalendarEvent> update(
    String id, {
    required String title,
    required DateTime date,
    required String notes,
  });
  Future<void> delete(String id);
  Future<void> setCompleted(String id, bool completed);

  Future<void> create({
    required String title,
    required DateTime date,
    required String notes,
  });
}

class HttpGoogleTasksService implements GoogleTasksService {
  HttpGoogleTasksService({
    required this.authorize,
    this.authorizeSilently,
    http.Client? client,
  }) : _client = client ?? http.Client();

  final Future<String?> Function() authorize;
  final Future<String?> Function()? authorizeSilently;
  final http.Client _client;
  static const _path = '/tasks/v1/lists/@default/tasks';

  @override
  Future<List<CalendarEvent>> fetchMonth(DateTime month) async {
    final token = await authorizeSilently?.call();
    if (token == null) return [];
    final first = DateTime.utc(month.year, month.month);
    final next = DateTime.utc(month.year, month.month + 1);
    final events = <CalendarEvent>[];
    String? pageToken;
    do {
      final response = await _client
          .get(
            Uri.https('tasks.googleapis.com', _path, {
              'dueMin': first.toIso8601String(),
              'dueMax': next.toIso8601String(),
              'maxResults': '100',
              'showCompleted': 'true',
              'showHidden': 'true',
              'pageToken': ?pageToken,
            }),
            headers: {'Authorization': 'Bearer $token'},
          )
          .timeout(const Duration(seconds: 15));
      _check(response);
      final body =
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      for (final item in body['items'] as List? ?? const []) {
        if (item is! Map<String, dynamic>) continue;
        final event = _parse(item);
        if (event != null && event.overlapsMonth(month)) events.add(event);
      }
      pageToken = body['nextPageToken'] as String?;
    } while (pageToken != null && pageToken.isNotEmpty);
    return events;
  }

  @override
  Future<CalendarEvent> update(
    String id, {
    required String title,
    required DateTime date,
    required String notes,
  }) async {
    final response = await _write('PATCH', id, {
      'title': title,
      'due': _dateOnly(date).toIso8601String(),
      'notes': notes,
    });
    return _parse(
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>,
        ) ??
        (throw const GoogleTasksException(GoogleTasksFailure.save));
  }

  @override
  Future<void> delete(String id) async {
    await _write('DELETE', id);
  }

  @override
  Future<void> setCompleted(String id, bool completed) async {
    await _write('PATCH', id, {
      'status': completed ? 'completed' : 'needsAction',
    });
  }

  static DateTime _dateOnly(DateTime date) =>
      DateTime.utc(date.year, date.month, date.day);

  static CalendarEvent? _parse(Map<String, dynamic> item) {
    final id = item['id'];
    final title = item['title'];
    final due = item['due'];
    if (id is! String ||
        title is! String ||
        due is! String ||
        due.length < 10 ||
        item['deleted'] == true) {
      return null;
    }
    final date = CalendarEvent.parseDateOnly(due.substring(0, 10));
    if (date == null) return null;
    return CalendarEvent(
      id: id,
      source: CalendarSource.googleTasks,
      title: title,
      category: '할일',
      start: date,
      end: date.add(const Duration(days: 1)),
      allDay: true,
      isCompleted: item['status'] == 'completed',
      memo: item['notes'] as String? ?? '',
    );
  }

  @override
  Future<void> create({
    required String title,
    required DateTime date,
    required String notes,
  }) async {
    await _write('POST', null, {
      'title': title,
      'due': _dateOnly(date).toIso8601String(),
      if (notes.isNotEmpty) 'notes': notes,
    });
  }

  Future<http.Response> _write(
    String method,
    String? id, [
    Map<String, String>? body,
  ]) async {
    final token = await authorize();
    if (token == null) {
      throw const GoogleTasksException(GoogleTasksFailure.authorization);
    }
    final uri = Uri.https('tasks.googleapis.com', _path);
    final request = http.Request(
      method,
      id == null ? uri : uri.replace(pathSegments: [...uri.pathSegments, id]),
    )..headers['Authorization'] = 'Bearer $token';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 15));
    _check(response);
    return response;
  }

  static void _check(http.Response response) {
    switch (response.statusCode) {
      case 401:
        throw const GoogleTasksException(GoogleTasksFailure.authorization);
      case 403:
        throw const GoogleTasksException(GoogleTasksFailure.permission);
      case >= 200 && < 300:
        return;
      default:
        throw const GoogleTasksException(GoogleTasksFailure.save);
    }
  }

  void close() => _client.close();
}
