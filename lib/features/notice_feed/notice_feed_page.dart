import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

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
  final _search = TextEditingController();
  String _selected = 'all';
  AuthSessionService? _auth;
  Future<NoticeFeed?>? _request;

  @override
  void initState() {
    super.initState();
    unawaited(_sources.initialize());
  }

  @override
  void dispose() {
    _search.dispose();
    if (widget.sources == null) _sources.dispose();
    super.dispose();
  }

  Future<void> _addSource() async {
    final id = await showDialog<String>(
      context: context,
      builder: (_) => NoticeSourceWizard(sources: _sources),
    );
    if (id != null && mounted) setState(() => _selected = id);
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
    }
  }

  Future<NoticeFeed?> _load() async {
    final base = _auth?.baseUrl;
    final api = widget.api ?? (base == null ? null : NoticeFeedApi(base));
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
        final selected = _sources.sources.any((s) => s.id == _selected)
            ? _selected
            : 'all';
        final query = _search.text.trim().toLowerCase();
        final feed = snapshot.data;
        final notices = (feed?.items ?? const <NoticeItem>[])
            .where(
              (item) =>
                  (selected == 'all' || item.sourceId == selected) &&
                  item.title.toLowerCase().contains(query),
            )
            .toList();
        final loading = snapshot.connectionState == ConnectionState.waiting;
        final message = switch (selected) {
          'department' => '연결된 학과 게시판이 없어요.',
          _ when !_sources.sources.any((s) => s.id == selected && s.builtIn) =>
            '이 수집처의 공지를 자동으로 불러올 수 없어요.',
          _ when !loading && (snapshot.hasError || feed?.unavailable == true) =>
            notices.isEmpty ? '공지를 불러오지 못했어요.' : '일부 공지를 불러오지 못했어요.',
          _ when !loading && feed?.stale == true => '이전에 수집한 공지가 포함되어 있어요.',
          _ => null,
        };
        return BaseView(
          backgroundColor: const Color(0xFFF6F7F9),
          mobileBuilder: (_) =>
              _body(notices, selected, false, loading, message),
          desktopBuilder: (_) =>
              _body(notices, selected, true, loading, message),
        );
      },
    ),
  );

  Widget _body(
    List<NoticeItem> notices,
    String selected,
    bool desktop,
    bool loading,
    String? message,
  ) => SingleChildScrollView(
    padding: EdgeInsets.fromLTRB(
      desktop ? 60 : 20,
      desktop ? 46 : 36,
      desktop ? 60 : 20,
      36,
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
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
                      '학교·학과·장학 공지를 한곳에서 확인해요.',
                      style: TextStyle(fontSize: 12, color: noticeMuted),
                    ),
                  ],
                ],
              ),
            ),
            NotificationBellButton(
              backgroundColor: noticeBrand,
              icon: SizedBox.square(
                dimension: 19,
                child: SvgPicture.asset(
                  'assets/icons/notice/bell.svg',
                  excludeFromSemantics: true,
                ),
              ),
            ),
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
                    onPressed: _sources.initialize,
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
                    for (final source in _sources.sources)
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
                              color: selected == source.id
                                  ? Colors.white
                                  : const Color(0xFF282F38),
                            ),
                          ),
                          backgroundColor: selected == source.id
                              ? Color(source.color)
                              : Colors.white,
                          surfaceTintColor: Colors.transparent,
                          shape: const StadiumBorder(),
                          side: BorderSide(
                            color: selected == source.id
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
              () => showDialog<void>(
                context: context,
                builder: (_) => NoticeSourceManager(sources: _sources),
              ),
            ),
          ],
        ),
        const SizedBox(height: 17),
        if (message != null)
          Row(
            children: [
              Expanded(child: Text(message)),
              if (selected == 'all' ||
                  selected == 'school' ||
                  selected == 'scholarship')
                TextButton(
                  onPressed: () => setState(() => _request = _load()),
                  child: const Text('다시 시도'),
                ),
            ],
          ),
        if (!loading && message == null && notices.isEmpty)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 32),
            child: Text(
              '표시할 공지가 없어요.',
              style: TextStyle(fontSize: 13, color: noticeMuted),
            ),
          ),
        for (final notice in notices)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: _NoticeCard(
              notice: notice,
              color: Color(
                _sources.sources
                    .firstWhere((s) => s.id == notice.sourceId)
                    .color,
              ),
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
  const _NoticeCard({required this.notice, required this.color});
  final NoticeItem notice;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(18),
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(17),
      border: Border.all(color: noticeBorder),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
          decoration: BoxDecoration(
            color: color.withValues(alpha: .094),
            borderRadius: BorderRadius.circular(5),
          ),
          child: Text(
            notice.badge,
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
          [notice.badge, ?notice.publishedOn].join(' · '),
          style: const TextStyle(fontSize: 12, height: 1.6, color: noticeMuted),
        ),
      ],
    ),
  );
}
