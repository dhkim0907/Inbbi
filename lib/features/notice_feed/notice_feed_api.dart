import 'dart:convert';

import 'package:http/http.dart' as http;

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

class NoticeFeedApi {
  NoticeFeedApi(this.baseUrl, {http.Client? client}) : _client = client;

  final Uri baseUrl;
  final http.Client? _client;

  Future<NoticeFeed> fetch({String? accessToken}) async {
    final feeds = await Future.wait([
      _public('scholarship', 'scholarship', '장학'),
      _public('school', 'school', '학교'),
      _public('iclass', 'school', 'I-Class'),
      _public('learning_center', 'school', '교수학습개발센터'),
      _public('future_mobility', 'school', '미래자동차사업단'),
      if (accessToken != null)
        _fetch(
          baseUrl.resolve('api/v1/course-notices'),
          'school',
          'I-Class 강의',
          headers: {'Authorization': 'Bearer $accessToken'},
        ),
    ]);
    final itemsByUrl = <String, NoticeItem>{};
    for (final feed in feeds) {
      for (final item in feed.items) {
        itemsByUrl.putIfAbsent(item.url, () => item);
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
      final response =
          await (_client?.get(uri, headers: headers) ??
                  http.get(uri, headers: headers))
              .timeout(const Duration(seconds: 12));
      if (response.statusCode != 200) {
        return const NoticeFeed([], unavailable: true);
      }
      final body =
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      final status = body['status'];
      return NoticeFeed(
        [
          for (final raw in body['items'] as List<dynamic>)
            if (_parse(raw, sourceId, badge) case final item?) item,
        ],
        unavailable: status == 'unavailable',
        stale: status == 'stale',
      );
    } catch (_) {
      return const NoticeFeed([], unavailable: true);
    }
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
