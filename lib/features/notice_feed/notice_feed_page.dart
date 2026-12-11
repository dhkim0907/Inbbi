import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/theme/app_text_styles.dart';
import '../../core/widgets/base_view.dart';
import '../../core/widgets/notification_bell_button.dart';
import '../auth/auth_scope.dart';
import '../auth/auth_session_service.dart';
import 'notice_feed_api.dart';
import 'notice_source_dialogs.dart';
import 'notice_sources.dart';

class NoticeFeedPage extends StatefulWidget {
  const NoticeFeedPage({super.key, this.sources, this.api, this.active = true});
  final NoticeSources? sources;
  final NoticeFeedApi? api;
  final bool active;
  @override
  State<NoticeFeedPage> createState() => _NoticeFeedPageState();
}

class _NoticeFeedPageState extends State<NoticeFeedPage> {
  late final _sources =
      widget.sources ?? NoticeSources(PreferencesNoticeSourceStorage());
  List<NoticeSource> get _filters => [
    ..._sources.sources.where((source) => source.builtIn),
    ..._sources.customBoards.where(
      (source) => _visibleCustomIds.value.contains(source.id),
    ),
  ];

  final _search = TextEditingController();
  String _selected = 'all';
  AuthSessionService? _auth;
  Future<NoticeFeed?>? _request;
  final _visibleCustomIds = ValueNotifier<Set<String>>(const {});
  final _customItems = <String, List<NoticeItem>>{};
  final _customErrors = <String, String>{};
  final _customSettings = <String, (String, String, String, String, String)>{};
  final _customRequests = <String, Object>{};

  NoticeFeedApi? get _api {
    final base = _auth?.baseUrl;
    return widget.api ?? (base == null ? null : NoticeFeedApi(base));
  }

  @override
  void initState() {
    super.initState();
    unawaited(_initializeSources());
  }

  @override
  void dispose() {
    _search.dispose();
    _visibleCustomIds.dispose();
    if (widget.sources == null) _sources.dispose();
    super.dispose();
  }

  Future<void> _initializeSources() async {
    await _sources.initialize();
    if (mounted && widget.active) await _refreshCustom();
  }

  Future<void> _addSource() async {
    final result = await showDialog<NoticeSourceResult>(
      context: context,
      builder: (_) => NoticeSourceWizard(sources: _sources, api: _api),
    );
    if (result == null || !mounted) return;
    final source = result.source;
    setState(() {
      _selected = result.items.isEmpty ? 'all' : source.id;
      _customSettings[source.id] = _settingsFor(source);
      _customItems[source.id] = result.items;
      _customErrors.remove(source.id);
      _updateVisibleCustomIds();
      _search.clear();
    });
  }

  Future<void> _manageSources() async {
    final before = {for (final board in _sources.customBoards) board.id: board};
    await showDialog<void>(
      context: context,
      builder: (_) => NoticeSourceManager(
        sources: _sources,
        api: _api,
        visibleCustomIds: _visibleCustomIds,
      ),
    );
    if (!mounted) return;
    final after = {for (final board in _sources.customBoards) board.id: board};
    final changed = {
      for (final board in after.values)
        if (before[board.id] case final previous?)
          if (previous.enabled != board.enabled ||
              _settingsFor(previous) != _settingsFor(board))
            board.id,
    };
    changed.addAll(after.keys.where((id) => !before.containsKey(id)));
    if (changed.isNotEmpty || before.keys.any((id) => !after.containsKey(id))) {
      await _refreshCustom(only: changed);
    }
  }

  (String, String, String, String, String) _settingsFor(NoticeSource board) => (
    board.url,
    board.rowSelector,
    board.titleSelector,
    board.linkSelector,
    board.dateSelector,
  );

  void _updateVisibleCustomIds() {
    final ids = {
      for (final entry in _customItems.entries)
        if (entry.value.isNotEmpty) entry.key,
    };
    if (!_sources.sources.any(
      (source) =>
          source.id == _selected && (source.builtIn || ids.contains(source.id)),
    )) {
      _selected = 'all';
    }
    _visibleCustomIds.value = ids;
  }

  Future<void> _refreshCustom({Set<String>? only}) async {
    final api = _api;
    final boards = _sources.customBoards.toList();
    final active = boards
        .where(
          (board) => board.enabled && (only == null || only.contains(board.id)),
        )
        .toList();
    final request = Object();
    setState(() {
      final ids = boards.map((board) => board.id).toSet();
      _customItems.removeWhere((id, _) => !ids.contains(id));
      _customErrors.removeWhere((id, _) => !ids.contains(id));
      _customSettings.removeWhere((id, _) => !ids.contains(id));
      _customRequests.removeWhere((id, _) => !ids.contains(id));
      for (final board in boards) {
        final settings = _settingsFor(board);
        if (_customSettings[board.id] != settings) {
          _customItems.remove(board.id);
          _customErrors.remove(board.id);
          _customRequests.remove(board.id);
          _customSettings[board.id] = settings;
        }
        if (!board.enabled) {
          _customErrors.remove(board.id);
          _customRequests.remove(board.id);
        }
      }
      _updateVisibleCustomIds();
      for (final board in active) {
        if (api == null) {
          _customRequests.remove(board.id);
          _customErrors[board.id] = '공지 수집 서버에 연결해 주세요.';
        } else {
          _customRequests[board.id] = request;
        }
      }
    });
    if (api == null) return;
    // The server processes up to four custom boards at once.
    for (var start = 0; start < active.length; start += 4) {
      final chunk = active
          .skip(start)
          .take(4)
          .where((board) => _customRequests[board.id] == request);
      final results = await Future.wait(
        chunk.map((board) async => (board.id, await api.fetchCustom(board))),
      );
      if (!mounted) return;
      setState(() {
        for (final (id, feed) in results) {
          if (_customRequests[id] != request) continue;
          _customRequests.remove(id);
          final error = feed.error;
          if (error == null) {
            _customItems[id] = feed.items;
            _customErrors.remove(id);
          } else {
            _customErrors[id] = error;
          }
        }
        _updateVisibleCustomIds();
      });
    }
  }

  void _retry() {
    if (_sources.customBoards.any((board) => board.id == _selected)) {
      unawaited(_refreshCustom(only: {_selected}));
    } else {
      setState(() => _request = _load());
      if (_selected == 'all') unawaited(_refreshCustom());
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final auth = AuthScope.maybeOf(context);
    if (!identical(_auth, auth) || (widget.active && _request == null)) {
      _auth = auth;
      _request = widget.active ? _load() : null;
    }
  }

  @override
  void didUpdateWidget(NoticeFeedPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && (!oldWidget.active || widget.api != oldWidget.api)) {
      _request = _load();
      if (_sources.ready) unawaited(_refreshCustom());
    }
  }

  Future<NoticeFeed?> _load() async {
    final api = _api;
    if (api == null) return null;
    String? token;
    try {
      token = await _auth?.refreshIfNeeded();
    } catch (_) {
      // Public notices remain available when the I-Class session cannot refresh.
    }
    return api.fetch(accessToken: token);
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<NoticeFeed?>(
    key: ObjectKey(_request),
    future: _request,
    builder: (context, snapshot) => AnimatedBuilder(
      animation: _sources,
      builder: (context, _) {
        final query = _search.text.trim().toLowerCase();
        final feed = snapshot.data;
        final board = _sources.customBoards
            .where((board) => board.id == _selected)
            .firstOrNull;
        final matching = <String, NoticeItem>{};
        final window = _api?.dateWindow ?? NoticeDateWindow(DateTime.now());
        for (final item in [
          ...?feed?.items,
          for (final source in _sources.customBoards)
            ...?_customItems[source.id],
        ]) {
          if (window.includes(item) &&
              (_selected == 'all' || item.sourceId == _selected) &&
              item.title.toLowerCase().contains(query)) {
            matching.putIfAbsent(item.url, () => item);
          }
        }
        final notices = matching.values.toList()
          ..sort(
            (a, b) => (b.publishedOn ?? '').compareTo(a.publishedOn ?? ''),
          );
        final loading =
            (board == null &&
                snapshot.connectionState == ConnectionState.waiting) ||
            (_selected == 'all'
                ? _customRequests.isNotEmpty
                : _customRequests.containsKey(_selected));
        final boardError = _customErrors[_selected];
        final message = switch (board) {
          _ when loading => null,
          NoticeSource(enabled: false) => '이 게시판의 수집을 일시정지했어요.',
          NoticeSource() when boardError != null =>
            notices.isNotEmpty ? '$boardError 이전에 가져온 공지를 표시해요.' : boardError,
          null when snapshot.hasError || feed?.unavailable == true =>
            notices.isEmpty ? '공지를 불러오지 못했어요.' : '일부 공지를 불러오지 못했어요.',
          null when _selected == 'all' && _customErrors.isNotEmpty =>
            '일부 추가 게시판을 불러오지 못했어요.',
          _ => null,
        };
        return BaseView(
          backgroundColor: const Color(0xFFF6F7F9),
          mobileBuilder: (_) => _body(
            notices,
            false,
            loading,
            message,
            board?.enabled != false,
            query.isNotEmpty,
          ),
          desktopBuilder: (_) => _body(
            notices,
            true,
            loading,
            message,
            board?.enabled != false,
            query.isNotEmpty,
          ),
        );
      },
    ),
  );

  Widget _body(
    List<NoticeItem> notices,
    bool desktop,
    bool loading,
    String? message,
    bool canRetry,
    bool searching,
  ) => SingleChildScrollView(
    padding: EdgeInsets.fromLTRB(
      desktop ? 40 : 20,
      desktop ? 32 : 24,
      desktop ? 40 : 20,
      36,
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '공지 모아보기',
                    style: AppTextStyles.heading1.copyWith(
                      fontSize: 27,
                      letterSpacing: -1,
                      color: const Color(0xFF282F38),
                    ),
                  ),
                  if (desktop) ...[
                    const SizedBox(height: 8),
                    const Text(
                      '학교·장학·I-Class 공지를 한곳에서 확인해요.',
                      style: TextStyle(fontSize: 12, color: noticeMuted),
                    ),
                  ],
                ],
              ),
            ),
            NotificationBellButton.outlined(),
          ],
        ),
        const SizedBox(height: 25),
        if (_sources.busy || loading) const LinearProgressIndicator(),
        if (_sources.error != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    _sources.error!,
                    style: const TextStyle(color: Colors.red, fontSize: 12),
                  ),
                ),
                if (!_sources.ready)
                  TextButton(
                    onPressed: _initializeSources,
                    child: const Text('다시 시도'),
                  ),
              ],
            ),
          ),
        TextField(
          key: const ValueKey('notice-search'),
          controller: _search,
          onChanged: (_) => setState(() {}),
          style: const TextStyle(fontSize: 13),
          decoration: noticeInput('공지 검색').copyWith(
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 18,
              vertical: 15,
            ),
          ),
        ),
        const SizedBox(height: 17),
        Row(
          children: [
            Expanded(
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    for (final source in _filters)
                      Padding(
                        padding: const EdgeInsets.only(right: 5),
                        child: ActionChip(
                          key: ValueKey('notice-filter:${source.id}'),
                          onPressed: () =>
                              setState(() => _selected = source.id),
                          label: Text(
                            source.name,
                            style: TextStyle(
                              fontSize: desktop ? 13 : 12,
                              fontWeight: FontWeight.w600,
                              color: _selected == source.id
                                  ? Colors.white
                                  : const Color(0xFF282F38),
                            ),
                          ),
                          backgroundColor: _selected == source.id
                              ? Color(source.color)
                              : Colors.white,
                          surfaceTintColor: Colors.transparent,
                          shape: const StadiumBorder(),
                          side: BorderSide(
                            color: _selected == source.id
                                ? Color(source.color)
                                : noticeBorder,
                          ),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 9,
                            vertical: 8,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(width: 7),
            _action(
              '공지 페이지 추가',
              const Text(
                '＋',
                style: TextStyle(fontSize: 24, color: noticeBrand),
              ),
              _addSource,
            ),
            const SizedBox(width: 5),
            _action(
              '수집처 설정',
              SizedBox.square(
                dimension: 19,
                child: SvgPicture.asset(
                  'assets/icons/notice/settings.svg',
                  excludeFromSemantics: true,
                ),
              ),
              _manageSources,
            ),
          ],
        ),
        const SizedBox(height: 17),
        if (message != null)
          Row(
            children: [
              Expanded(child: Text(message)),
              if (canRetry)
                TextButton(onPressed: _retry, child: const Text('다시 시도')),
            ],
          ),
        if (!loading && message == null && notices.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 32),
            child: Text(
              searching ? '표시할 공지가 없어요.' : '최근 한 달 공지가 없어요.',
              style: const TextStyle(fontSize: 13, color: noticeMuted),
            ),
          ),
        for (final notice in notices)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: _NoticeCard(
              notice: notice,
              color: Color(
                _filters.firstWhere((s) => s.id == notice.sourceId).color,
              ),
              badge: _sources.customBoards
                  .where((board) => board.id == notice.sourceId)
                  .firstOrNull
                  ?.name,
            ),
          ),
      ],
    ),
  );

  Widget _action(String tooltip, Widget icon, VoidCallback onPressed) =>
      Container(
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: noticeBorder),
        ),
        child: IconButton(
          tooltip: tooltip,
          onPressed: !_sources.ready || _sources.busy ? null : onPressed,
          padding: EdgeInsets.zero,
          constraints: const BoxConstraints.tightFor(width: 38, height: 39),
          icon: icon,
        ),
      );
}

class _NoticeCard extends StatelessWidget {
  const _NoticeCard({required this.notice, required this.color, this.badge});
  final NoticeItem notice;
  final Color color;
  final String? badge;
  @override
  Widget build(BuildContext context) {
    final uri = Uri.tryParse(notice.url.trim());
    final canOpen =
        uri != null &&
        (uri.scheme == 'http' || uri.scheme == 'https') &&
        uri.host.isNotEmpty;

    return Material(
      color: Colors.white,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(17),
        side: const BorderSide(color: noticeBorder),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: canOpen ? () => _openOriginal(context, uri) : null,
        child: SizedBox(
          width: double.infinity,
          child: Padding(
            padding: const EdgeInsets.all(19),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 5,
                  ),
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: .094),
                    borderRadius: BorderRadius.circular(5),
                  ),
                  child: Text(
                    badge ?? notice.badge,
                    style: TextStyle(
                      fontSize: 11,
                      height: 1.1,
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                ),
                const SizedBox(height: 11),
                Text(
                  notice.title,
                  style: const TextStyle(
                    fontSize: 15,
                    height: 1.6,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF282F38),
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  [badge ?? notice.badge, ?notice.publishedOn].join(' · '),
                  style: const TextStyle(
                    fontSize: 12,
                    height: 1.6,
                    color: noticeMuted,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _openOriginal(BuildContext context, Uri uri) async {
    try {
      if (await launchUrl(uri, mode: LaunchMode.externalApplication)) return;
    } on Exception {
      // Report platform launch failures in the same way as a false result.
    }
    if (!context.mounted) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(const SnackBar(content: Text('공지 원문을 열 수 없어요.')));
  }
}
