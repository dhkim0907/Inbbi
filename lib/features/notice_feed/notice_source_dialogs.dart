import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/layout/app_breakpoints.dart';
import 'notice_feed_api.dart';
import 'notice_sources.dart';

const noticeBrand = Color(0xFF3674BF);
const noticeMuted = Color(0xFF8795A9);
const noticeBorder = Color(0xFFE4E9F0);

InputDecoration noticeInput(String hint) => InputDecoration(
  hintText: hint,
  filled: true,
  fillColor: Colors.white,
  contentPadding: const EdgeInsets.symmetric(horizontal: 13, vertical: 13),
  border: OutlineInputBorder(
    borderRadius: BorderRadius.circular(10),
    borderSide: const BorderSide(color: noticeBorder),
  ),
  enabledBorder: OutlineInputBorder(
    borderRadius: BorderRadius.circular(10),
    borderSide: const BorderSide(color: noticeBorder),
  ),
  focusedBorder: OutlineInputBorder(
    borderRadius: BorderRadius.circular(10),
    borderSide: const BorderSide(color: noticeBrand, width: 2),
  ),
);

class NoticePanel extends StatelessWidget {
  const NoticePanel({
    super.key,
    required this.title,
    this.subtitle,
    required this.body,
    this.actions = const [],
    this.width = 860,
    this.busy = false,
    this.compact = false,
  });
  final String title;
  final String? subtitle;
  final Widget body;
  final List<Widget> actions;
  final double width;
  final bool busy;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final narrow = AppBreakpoints.of(context) == ScreenSize.mobile;
    final mobile = narrow && !compact;
    return Theme(
      data: Theme.of(context).copyWith(
        colorScheme: Theme.of(context).colorScheme
            .copyWith(primary: noticeBrand),
        filledButtonTheme: FilledButtonThemeData(
          style: FilledButton.styleFrom(
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(10),
            ),
            minimumSize: const Size(0, 44),
          ),
        ),
        outlinedButtonTheme: OutlinedButtonThemeData(
          style: OutlinedButton.styleFrom(
            foregroundColor: noticeBrand,
            side: const BorderSide(color: noticeBorder),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(8),
            ),
            textStyle: Theme.of(context).textTheme.labelLarge
                ?.copyWith(fontSize: 11),
          ),
        ),
      ),
      child: PopScope(
        canPop: !busy,
        child: Dialog(
          backgroundColor: Colors.white,
          surfaceTintColor: Colors.transparent,
          insetPadding: mobile
              ? EdgeInsets.zero
              : EdgeInsets.symmetric(
                  horizontal: narrow ? 17 : 24,
                  vertical: 24,
                ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(mobile ? 0 : 20),
          ),
          child: SafeArea(
            child: ConstrainedBox(
              constraints: BoxConstraints(
                maxWidth: width,
                maxHeight: mobile ? double.infinity : 760,
              ),
              child: Column(
                mainAxisSize: mobile ? MainAxisSize.max : MainAxisSize.min,
                children: [
                  Padding(
                    padding: EdgeInsets.fromLTRB(mobile ? 20 : 24, 20, 20, 20),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                title,
                                style: const TextStyle(
                                  fontSize: 20,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              if (subtitle != null) ...[
                                const SizedBox(height: 6),
                                Text(
                                  subtitle!,
                                  style: const TextStyle(
                                    fontSize: 12,
                                    color: noticeMuted,
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                        IconButton(
                          constraints: compact
                              ? const BoxConstraints.tightFor(
                                  width: 32,
                                  height: 32,
                                )
                              : null,
                          padding: compact ? EdgeInsets.zero : null,
                          style: compact
                              ? IconButton.styleFrom(
                                  minimumSize: const Size(32, 32),
                                  tapTargetSize:
                                      MaterialTapTargetSize.shrinkWrap,
                                )
                              : null,
                          tooltip: '닫기',
                          onPressed: busy ? null : () => Navigator.pop(context),
                          icon: const Icon(
                            Icons.close,
                            size: 20,
                            color: noticeMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Divider(height: 1, color: noticeBorder),
                  Flexible(
                    fit: mobile ? FlexFit.tight : FlexFit.loose,
                    child: SingleChildScrollView(
                      padding: EdgeInsets.fromLTRB(
                        compact
                            ? 27
                            : mobile
                            ? 20
                            : 24,
                        compact ? 25 : 20,
                        compact
                            ? 27
                            : mobile
                            ? 20
                            : 24,
                        compact ? 25 : 26,
                      ),
                      child: body,
                    ),
                  ),
                  if (actions.isNotEmpty) ...[
                    const Divider(height: 1, color: noticeBorder),
                    Padding(
                      padding: compact
                          ? const EdgeInsets.fromLTRB(27, 18, 27, 18)
                          : const EdgeInsets.fromLTRB(20, 15, 20, 40),
                      child: Row(children: actions),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class NoticeColors extends StatelessWidget {
  const NoticeColors({
    super.key,
    required this.color,
    required this.onSelected,
  });
  final int color;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final small = constraints.maxWidth < 326;
      return Wrap(
        spacing: small ? 8 : 10,
        runSpacing: 10,
        children: [
          for (final value in NoticeSources.colors)
            Semantics(
              key: ValueKey('notice-color-$value'),
              selected: color == value,
              button: true,
              label: '${value.toRadixString(16)} 색상',
              child: InkWell(
                onTap: () => onSelected(value),
                customBorder: const CircleBorder(),
                child: Container(
                  width: small ? 28 : 32,
                  height: small ? 28 : 32,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: Color(value),
                    border: color == value
                        ? Border.all(color: Colors.white, width: 3)
                        : null,
                    boxShadow: color == value
                        ? [BoxShadow(color: Color(value), spreadRadius: 2)]
                        : null,
                  ),
                  child: color == value
                      ? const Icon(Icons.check, color: Colors.white, size: 19)
                      : null,
                ),
              ),
            ),
        ],
      );
    },
  );
}

typedef NoticeSourceResult = ({NoticeSource source, List<NoticeItem> items});

class NoticeSourceWizard extends StatefulWidget {
  const NoticeSourceWizard({
    super.key,
    required this.sources,
    this.source,
    this.api,
  });

  final NoticeSources sources;
  final NoticeSource? source;
  final NoticeFeedApi? api;

  @override
  State<NoticeSourceWizard> createState() => _NoticeSourceWizardState();
}

class _NoticeSourceWizardState extends State<NoticeSourceWizard> {
  final _form = GlobalKey<FormState>();
  late final _name = TextEditingController(text: widget.source?.name);
  late final _url = TextEditingController(text: widget.source?.url);
  late final _id =
      widget.source?.id ?? 'custom:${DateTime.now().microsecondsSinceEpoch}';
  late int _color = widget.source?.color ?? NoticeSources.colors.first;
  NoticeSource? _candidate;
  List<NoticeItem> _preview = [];
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _url.dispose();
    super.dispose();
  }

  Future<void> _loadPreview() async {
    if (!_form.currentState!.validate()) return;
    final api = widget.api;
    if (api == null) {
      setState(() => _error = '공지 수집 서버에 연결해 주세요.');
      return;
    }
    final url = _url.text.trim();
    final previous = widget.source;
    final keepSelectors = previous?.url == url;
    final source = (previous ?? NoticeSource(id: _id, name: '', color: _color))
        .copyWith(
          name: _name.text.trim(),
          url: url,
          color: _color,
          rowSelector: keepSelectors ? null : '',
          titleSelector: keepSelectors ? null : '',
          linkSelector: keepSelectors ? null : '',
          dateSelector: keepSelectors ? null : '',
        );
    setState(() {
      _busy = true;
      _error = null;
    });
    FocusScope.of(context).unfocus();
    final feed = await api.fetchCustom(source);
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (feed.error == null) {
        _candidate = source;
        _preview = feed.items;
      } else {
        _error = feed.error;
      }
    });
  }

  Future<void> _save() async {
    final source = _candidate;
    if (source == null) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final saved = await widget.sources.put(source);
    if (!mounted) return;
    if (saved) {
      Navigator.pop(context, (source: source, items: _preview));
    } else {
      setState(() {
        _busy = false;
        _error = widget.sources.error;
      });
    }
  }

  Widget _field(String label, Widget field) => Padding(
    padding: const EdgeInsets.only(bottom: 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(fontSize: 12, color: noticeMuted)),
        const SizedBox(height: 9),
        field,
      ],
    ),
  );

  Widget _registration() => Form(
    key: _form,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          '어떤 페이지를 추가할까요?',
          style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 10),
        const Text(
          '공지 목록이 있는 게시판 주소를 입력해주세요.',
          style: TextStyle(fontSize: 12, color: noticeMuted),
        ),
        const SizedBox(height: 28),
        _field(
          '페이지 이름 / 카테고리 이름 *',
          TextFormField(
            key: const ValueKey('notice-source-name'),
            controller: _name,
            maxLength: 40,
            decoration: noticeInput('예: 동아리 게시판').copyWith(counterText: ''),
            validator: (v) =>
                v == null || v.trim().isEmpty ? '페이지 이름을 입력해 주세요.' : null,
          ),
        ),
        _field(
          '페이지 URL *',
          TextFormField(
            key: const ValueKey('notice-source-url'),
            controller: _url,
            keyboardType: TextInputType.url,
            decoration: noticeInput('https://example.com/notices'),
            validator: (value) {
              final uri = Uri.tryParse(value?.trim() ?? '');
              return uri?.scheme == 'https' &&
                      uri?.hasFragment == false &&
                      NoticeSources.validUrl(value ?? '')
                  ? null
                  : '공개 게시판의 HTTPS 목록 주소를 입력해 주세요.';
            },
          ),
        ),
        const Text(
          '공지 하나의 상세 주소가 아닌, 목록 페이지 주소를 넣어주세요.',
          style: TextStyle(fontSize: 11, color: noticeMuted),
        ),
        const SizedBox(height: 24),
        _field(
          '카테고리 색상',
          NoticeColors(
            color: _color,
            onSelected: (v) => setState(() => _color = v),
          ),
        ),
      ],
    ),
  );

  Widget _previewBody() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Text(
        '실제 공지 미리보기',
        style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
      ),
      const SizedBox(height: 12),
      if (_preview.isEmpty) const Text('게시일을 확인할 수 있는 최근 한 달 공지가 없어요.'),
      for (final notice in _preview.take(3))
        ListTile(
          title: Text(notice.title),
          subtitle: Text([?notice.publishedOn, notice.url].join(' · ')),
        ),
    ],
  );

  @override
  Widget build(BuildContext context) {
    final previewing = _candidate != null;
    return NoticePanel(
      title: widget.source == null ? '공지 페이지 추가' : '공지 페이지 설정',
      busy: _busy,
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (previewing)
            _previewBody()
          else
            IgnorePointer(ignoring: _busy, child: _registration()),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 16),
              child: Text(_error!, style: const TextStyle(color: Colors.red)),
            ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: _busy
              ? null
              : previewing
              ? () => setState(() {
                  _candidate = null;
                  _error = null;
                })
              : () => Navigator.pop(context),
          child: Text(previewing ? '이전' : '취소'),
        ),
        const Spacer(),
        FilledButton(
          onPressed: _busy
              ? null
              : previewing
              ? _save
              : _loadPreview,
          child: Text(previewing ? '설정 저장' : '공지 미리보기'),
        ),
      ],
    );
  }
}

class NoticeSourceEditor extends StatefulWidget {
  const NoticeSourceEditor({
    super.key,
    required this.sources,
    required this.source,
  });
  final NoticeSources sources;
  final NoticeSource source;
  @override
  State<NoticeSourceEditor> createState() => _NoticeSourceEditorState();
}

class _NoticeSourceEditorState extends State<NoticeSourceEditor> {
  late final _name = TextEditingController(text: widget.source.name);
  late int _color = widget.source.color;
  bool _busy = false;
  String? _error;
  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => NoticePanel(
    title: widget.source.builtIn ? '${widget.source.name} · 색상 변경' : '카테고리 수정',
    width: widget.source.builtIn ? 400 : 430,
    compact: true,
    busy: _busy,
    body: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (!widget.source.builtIn) ...[
          const Text(
            '카테고리 이름',
            style: TextStyle(fontSize: 12, color: noticeMuted),
          ),
          const SizedBox(height: 9),
          TextField(
            key: const ValueKey('notice-category-name'),
            controller: _name,
            readOnly: widget.source.builtIn,
            maxLength: 40,
            decoration: noticeInput('카테고리 이름').copyWith(counterText: ''),
          ),
          const SizedBox(height: 20),
        ],
        if (!widget.source.builtIn) ...[
          const Text(
            '카테고리 색상',
            style: TextStyle(fontSize: 12, color: noticeMuted),
          ),
          const SizedBox(height: 12),
        ],
        NoticeColors(
          color: _color,
          onSelected: (color) => setState(() => _color = color),
        ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: Text(_error!, style: const TextStyle(color: Colors.red)),
          ),
      ],
    ),
    actions: [
      TextButton(
        onPressed: _busy ? null : () => Navigator.pop(context),
        child: const Text('취소'),
      ),
      const Spacer(),
      FilledButton(
        style: FilledButton.styleFrom(backgroundColor: noticeBrand),
        onPressed: _busy
            ? null
            : () async {
                setState(() => _busy = true);
                final saved = await widget.sources.put(
                  widget.source.copyWith(
                    name: _name.text.trim(),
                    color: _color,
                  ),
                );
                if (!context.mounted) return;
                if (saved) {
                  Navigator.pop(context);
                } else {
                  setState(() {
                    _busy = false;
                    _error = widget.sources.error;
                  });
                }
              },
        child: const Text('저장'),
      ),
    ],
  );
}

class NoticeSourceManager extends StatelessWidget {
  const NoticeSourceManager({
    super.key,
    required this.sources,
    required this.visibleCustomIds,
    this.api,
  });
  final ValueListenable<Set<String>> visibleCustomIds;
  final NoticeSources sources;
  final NoticeFeedApi? api;

  Future<void> _delete(BuildContext context, NoticeSource source) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('카테고리 삭제'),
        content: Text('“${source.name}” 수집처를 삭제할까요?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('취소'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('삭제'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await sources.remove(source.id);
    }
  }

  Widget _sourceRow(BuildContext context, NoticeSource source) => LayoutBuilder(
    builder: (context, constraints) {
      final controls = Wrap(
        spacing: 6,
        runSpacing: 6,
        children: [
          OutlinedButton(
            onPressed: sources.busy
                ? null
                : () => showDialog<void>(
                    context: context,
                    builder: (_) =>
                        NoticeSourceEditor(sources: sources, source: source),
                  ),
            child: Text(source.builtIn ? '색상' : '이름·색상'),
          ),
          if (!source.builtIn)
            OutlinedButton(
              onPressed: sources.busy
                  ? null
                  : () => showDialog<NoticeSourceResult>(
                      context: context,
                      builder: (_) => NoticeSourceWizard(
                        sources: sources,
                        source: source,
                        api: api,
                      ),
                    ),
              child: const Text('수집 설정'),
            ),
          TextButton(
            onPressed: source.builtIn || sources.busy
                ? null
                : () => _delete(context, source),
            style: TextButton.styleFrom(
              foregroundColor: const Color(0xFFCF6467),
              textStyle: Theme.of(context).textTheme.labelLarge
                  ?.copyWith(fontSize: 11),
            ),
            child: const Text('삭제'),
          ),
        ],
      );
      final identity = Row(
        children: [
          Container(
            width: 13,
            height: 13,
            decoration: BoxDecoration(
              color: Color(source.color),
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 9),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  source.name,
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 5),
                if (!source.enabled)
                  const Text(
                    '일시정지',
                    style: TextStyle(fontSize: 10, color: noticeMuted),
                  ),
                Text(
                  source.builtIn ? '기본 · 색상 변경 가능' : source.url,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 10, color: noticeMuted),
                ),
              ],
            ),
          ),
        ],
      );
      final toggle = Column(
        children: [
          const Text(
            '공지 수집',
            style: TextStyle(fontSize: 9, color: noticeMuted),
          ),
          Switch.adaptive(
            value: source.enabled,
            activeTrackColor: noticeBrand,
            onChanged: sources.busy
                ? null
                : (value) async {
                    final saved = await sources.put(
                      source.copyWith(enabled: value),
                    );
                    if (saved && !value && context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text('수집을 일시정지했어요. 기존 공지는 유지됩니다.'),
                        ),
                      );
                    }
                  },
          ),
        ],
      );
      if (constraints.maxWidth >= 540) {
        return Row(
          children: [
            Expanded(child: identity),
            const SizedBox(width: 9),
            toggle,
            const SizedBox(width: 9),
            controls,
          ],
        );
      }
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: identity),
              toggle,
            ],
          ),
          controls,
        ],
      );
    },
  );

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: Listenable.merge([sources, visibleCustomIds]),
    builder: (context, _) => NoticePanel(
      title: '공지 페이지 설정',
      subtitle: '수정할 페이지를 선택해주세요.',
      width: 630,
      busy: sources.busy,
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final builtIn in [true, false]) ...[
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
              child: Text(
                builtIn ? '기본 카테고리' : '추가한 카테고리',
                style: const TextStyle(
                  fontSize: 12,
                  color: noticeMuted,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ),
            for (final source in sources.sources.where(
              (s) => builtIn
                  ? s.builtIn && s.id != 'all'
                  : !s.builtIn && visibleCustomIds.value.contains(s.id),
            )) ...[
              _sourceRow(context, source),
              const Divider(height: 24, color: noticeBorder),
            ],
          ],
          if (sources.error != null)
            Text(
              sources.error!,
              style: const TextStyle(color: Colors.red, fontSize: 12),
            ),
        ],
      ),
    ),
  );
}
