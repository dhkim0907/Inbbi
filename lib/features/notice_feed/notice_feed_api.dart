import 'dart:convert';

import 'package:http/http.dart' as http;

import '../auth/iclass_sync_cache.dart';
import 'notice_sources.dart';

class NoticeItem {
  const NoticeItem({
    required this.sourceId,
    required this.badge,
    required this.title,
    required this.url,
    this.publishedOn,
  });

  final String sourceId;
  final String badge;
  final String title;
  final String url;
  final String? publishedOn;
}

class NoticeFeed {
  const NoticeFeed(this.items, {this.unavailable = false, this.stale = false});

  final List<NoticeItem> items;
  final bool unavailable;
  final bool stale;
}

class CustomNoticeFeed {
  const CustomNoticeFeed(this.items, this.status);

  final List<NoticeItem> items;
  final String status;

  String? get error => switch (status) {
    'ready' => null,
    'invalid_url' => '공개 게시판의 HTTPS 목록 주소를 입력해 주세요.',
    'unsupported_site' => '이 사이트는 아직 수집 대상에 등록되지 않았어요.',
    'not_found' => '페이지를 찾을 수 없어요. 게시판 주소를 확인해 주세요.',
    'access_restricted' => '로그인이 필요하거나 접근이 제한된 페이지예요.',
    'redirected' => '다른 주소로 이동하는 페이지예요. 최종 게시판 주소를 입력해 주세요.',
    'unsupported_page' => '읽을 수 있는 HTML 게시판이 아니에요.',
    'invalid_selectors' => '이 게시판의 저장된 수집 설정을 적용할 수 없어요.',
    'no_items' => '공지 글을 찾지 못했어요. 공개 공지 목록 주소를 확인해 주세요.',
    _ => '게시판에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.',
  };
}

class NoticeDateWindow {
  NoticeDateWindow(DateTime now)
    : end = _koreaDate(now),
      start = _oneMonthBefore(_koreaDate(now));

  final DateTime start;
  final DateTime end;

  static DateTime _koreaDate(DateTime now) {
    final korea = now.toUtc().add(const Duration(hours: 9));
    return DateTime.utc(korea.year, korea.month, korea.day);
  }

  static DateTime _oneMonthBefore(DateTime date) {
    final lastDay = DateTime.utc(date.year, date.month, 0);
    final day = date.day > lastDay.day ? lastDay.day : date.day;
    return DateTime.utc(lastDay.year, lastDay.month, day);
  }

  bool includes(NoticeItem item) {
    final publishedOn = item.publishedOn;
    if (publishedOn == null || publishedOn.length != 10) return false;
    final date = DateTime.tryParse('${publishedOn}T00:00:00Z');
    return date != null &&
        date.toIso8601String().startsWith(publishedOn) &&
        !date.isBefore(start) &&
        !date.isAfter(end);
  }
}

class NoticeFeedApi {
  NoticeFeedApi(this.baseUrl, {http.Client? client, DateTime Function()? clock})
    : _client = client,
      _clock = clock ?? DateTime.now,
      _syncCache = client == null
          ? IClassSyncCache.instance
          : IClassSyncCache(client: client);

  final Uri baseUrl;
  final http.Client? _client;
  final DateTime Function() _clock;
  final IClassSyncCache _syncCache;

  NoticeDateWindow get dateWindow => NoticeDateWindow(_clock());

  Future<CustomNoticeFeed> fetchCustom(NoticeSource source) async {
    final uri = baseUrl.resolve('api/v1/notices/custom');
    final automatic =
        source.rowSelector.isEmpty ||
        source.rowSelector == NoticeSource.legacySampleRow;
    final headers = {'Content-Type': 'application/json'};
    final body = jsonEncode({
      'url': source.url,
      if (!automatic) ...{
        'row': source.rowSelector,
        'title': source.titleSelector,
        'link': source.linkSelector,
        'date': source.dateSelector,
      },
    });
    try {
      final response =
          await (_client?.post(uri, headers: headers, body: body) ??
                  http.post(uri, headers: headers, body: body))
              .timeout(const Duration(seconds: 12));
      if (response.statusCode == 422) {
        return const CustomNoticeFeed([], 'invalid_selectors');
      }
      if (response.statusCode != 200) {
        return const CustomNoticeFeed([], 'unavailable');
      }
      final data =
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      final window = dateWindow;
      final items = [
        for (final raw in data['items'] as List<dynamic>)
          if (_parse(raw, source.id, source.name) case final item?
              when window.includes(item))
            item,
      ]..sort((a, b) => b.publishedOn!.compareTo(a.publishedOn!));
      return CustomNoticeFeed(items, data['status'] as String);
    } catch (_) {
      return const CustomNoticeFeed([], 'unavailable');
    }
  }

  Future<NoticeFeed> fetch({String? accessToken}) async {
    final feeds = await Future.wait([
      _public('scholarship', 'scholarship', '장학'),
      _public('school', 'school', '학교'),
      _public('iclass', 'iclass', 'I-Class'),
      _public('learning_center', 'school', '교수학습개발센터'),
      _public('future_mobility', 'school', '미래자동차사업단'),
      if (accessToken != null)
        _fetch(
          baseUrl.resolve('api/v1/course-notices'),
          'iclass',
          'I-Class',
          headers: {'Authorization': 'Bearer $accessToken'},
        ),
    ]);
    final window = dateWindow;
    final itemsByUrl = <String, NoticeItem>{};
    for (final feed in feeds) {
      for (final item in feed.items) {
        if (window.includes(item)) itemsByUrl.putIfAbsent(item.url, () => item);
      }
    }
    final items = itemsByUrl.values.toList()
      ..sort((a, b) => (b.publishedOn ?? '').compareTo(a.publishedOn ?? ''));
    return NoticeFeed(
      items,
      unavailable: feeds.any((feed) => feed.unavailable),
      stale: feeds.any((feed) => feed.stale),
    );
  }

  Future<NoticeFeed> _public(String key, String sourceId, String badge) =>
      _fetch(
        baseUrl
            .resolve('api/v1/notices/public')
            .replace(queryParameters: {'source': key}),
        sourceId,
        badge,
      );

  Future<NoticeFeed> _fetch(
    Uri uri,
    String sourceId,
    String badge, {
    Map<String, String>? headers,
  }) async {
    try {
      final token = headers?['Authorization']?.replaceFirst('Bearer ', '');
      final body = uri.path.endsWith('/course-notices') && token != null
          ? (await _syncCache.fetchResource(
              baseUrl: baseUrl,
              token: token,
              key: 'course-notices',
            )).body
          : await _fetchJson(uri, headers);
      final status = body['status'];
      return NoticeFeed(
        [
          for (final raw in body['items'] as List<dynamic>)
            ?_parse(raw, sourceId, badge),
        ],
        unavailable: status == 'unavailable',
        stale: status == 'stale',
      );
    } catch (_) {
      return const NoticeFeed([], unavailable: true);
    }
  }

  Future<Map<String, dynamic>> _fetchJson(
    Uri uri,
    Map<String, String>? headers,
  ) async {
    final response =
        await (_client?.get(uri, headers: headers) ??
                http.get(uri, headers: headers))
            .timeout(const Duration(seconds: 12));
    if (response.statusCode != 200) {
      throw StateError('Notice feed HTTP ${response.statusCode}');
    }
    return jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
  }

  NoticeItem? _parse(Object? raw, String sourceId, String badge) {
    if (raw is! Map<String, dynamic>) return null;
    final title = raw['title'];
    final url = raw['url'];
    final date = raw['publishedOn'];
    if (title is! String || title.trim().isEmpty || url is! String) return null;
    return NoticeItem(
      sourceId: sourceId,
      title: title,
      badge: badge,
      url: url,
      publishedOn: date is String ? date : null,
    );
  }
}
