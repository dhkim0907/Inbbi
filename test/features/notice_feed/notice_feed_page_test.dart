import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:inbbi/features/notice_feed/notice_feed_api.dart';
import 'package:inbbi/core/theme/app_theme.dart';
import 'package:inbbi/features/notice_feed/notice_feed_page.dart';
import 'package:inbbi/features/notice_feed/notice_source_dialogs.dart';
import 'package:inbbi/features/notice_feed/notice_sources.dart';
import 'package:inbbi/features/notification/notification_scope.dart';
import 'package:inbbi/features/notification/notification_service.dart';

import 'notice_sources_test.dart' show MemoryNoticeStorage;
import '../../support/ui_review.dart';

class _Storage implements NotificationStorage {
  @override
  Future<String?> load() async => null;
  @override
  Future<void> save(String value) async {}
}

NoticeFeedApi _noticeApi({bool Function()? customUnavailable}) => NoticeFeedApi(
  Uri.parse('https://inbbi.test/'),
  clock: () => DateTime.utc(2026, 12, 9),
  client: MockClient((request) async {
    if (request.url.path == '/api/v1/iclass/sync-manifest') {
      if (request.headers['If-None-Match'] == '"notice-manifest"') {
        return http.Response('', 304, headers: {'etag': '"notice-manifest"'});
      }
      return http.Response(
        jsonEncode({
          'cacheScope': 'notice-test-scope',
          'resources': {
            'course-notices': {
              'path': '/api/v1/course-notices',
              'revision': 'notice-revision',
              'status': 'ready',
              'collectedAt': '2026-12-09T00:00:00Z',
            },
          },
        }),
        200,
        headers: {'etag': '"notice-manifest"'},
      );
    }
    if (request.url.path == '/api/v1/notices/custom') {
      expect(request.method, 'POST');
      final input = jsonDecode(request.body) as Map<String, dynamic>;
      final unavailable = customUnavailable?.call() == true;
      final status = input['url'] == 'https://example.com/unlisted'
          ? 'unsupported_site'
          : unavailable
          ? 'unavailable'
          : 'ready';
      return http.Response(
        jsonEncode({
          'status': status,
          'items': [
            if (status == 'ready' &&
                input['url'] != 'https://example.com/empty')
              {
                'title': '게시판에서 읽은 실제 형식의 공지',
                'url': 'https://example.com/articles/1',
                'publishedOn': '2026-12-09',
              },
          ],
        }),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      );
    }
    final courseNotice = request.url.path == '/api/v1/course-notices';
    if (courseNotice) {
      expect(request.headers['Authorization'], 'Bearer test-token');
    } else {
      expect(request.url.path, '/api/v1/notices/public');
    }
    final source = courseNotice
        ? 'course'
        : request.url.queryParameters['source'];
    final titles = switch (source) {
      'school' => ['공식 학사일정 안내'],
      'iclass' => ['I-Class 공개 게시글'],
      'course' => ['수강 강의 게시글'],
      'scholarship' => ['공식 장학금 신청 안내'],
      'learning_center' => ['교수학습개발센터 공지'],
      _ => <String>[],
    };
    return http.Response(
      jsonEncode({
        'status': 'ready',
        'items': [
          for (final title in titles)
            {
              'title': title,
              'url': 'https://www.inha.ac.kr/$source',
              'publishedOn': '2026-12-09',
            },
        ],
      }),
      200,
      headers: {
        'content-type': 'application/json; charset=utf-8',
        if (courseNotice) 'x-iclass-revision': 'notice-revision',
      },
    );
  }),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({}));
  setUpAll(loadReviewFonts);
  test('공개 공지와 강의 공지를 같은 I-Class 분류로 가져온다', () async {
    final feed = await _noticeApi().fetch(accessToken: 'test-token');
    final items = feed.items.where((item) => item.sourceId == 'iclass');
    expect(
      items.map((item) => item.title),
      unorderedEquals(['I-Class 공개 게시글', '수강 강의 게시글']),
    );
    expect(items.map((item) => item.badge), everyElement('I-Class'));
  });

  test('한국 날짜 기준 한 달 경계와 월말을 계산한다', () {
    // 한국 날짜로는 3월 31일이고, 전월은 2월 28일까지다.
    final window = NoticeDateWindow(DateTime.utc(2026, 3, 30, 15));
    bool includes(String? date) => window.includes(
      NoticeItem(
        sourceId: 'school',
        badge: '학교',
        title: '테스트 공지',
        url: 'https://www.inha.ac.kr/notice',
        publishedOn: date,
      ),
    );
    expect(includes('2026-02-28'), isTrue);
    expect(includes('2026-03-31'), isTrue);
    for (final date in ['2026-02-27', '2026-04-01', '2026-02-30', null]) {
      expect(includes(date), isFalse, reason: '$date');
    }
  });

  test('오래되거나 날짜가 없는 항목은 공식·추가 게시판에서 제외한다', () async {
    final api = NoticeFeedApi(
      Uri.parse('https://inbbi.test/'),
      clock: () => DateTime.utc(2026, 12, 9),
      client: MockClient(
        (_) async => http.Response(
          jsonEncode({
            'status': 'ready',
            'items': [
              for (final (index, date) in [
                '2026-11-08',
                '2026-11-09',
                '2026-12-09',
                '2026-12-10',
                null,
              ].indexed)
                {
                  'title': '테스트 공지 $index',
                  'url': 'https://www.inha.ac.kr/notice/$index',
                  'publishedOn': date,
                },
            ],
          }),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        ),
      ),
    );
    final official = await api.fetch(accessToken: 'test-token');
    final custom = await api.fetchCustom(
      const NoticeSource(
        id: 'custom:test',
        name: '테스트 게시판',
        color: 0xFF3674BF,
        url: 'https://www.inha.ac.kr/notice',
      ),
    );
    for (final items in [official.items, custom.items]) {
      expect(items.map((item) => item.publishedOn), [
        '2026-12-09',
        '2026-11-09',
      ]);
    }
  });

  for (final width in [390.0, 839.0, 840.0, 1207.0]) {
    testWidgets('공지 검색·분류·빈 목록·복귀 및 긴 검색어 너비 $width', (tester) async {
      tester.view.physicalSize = Size(width, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final sources = NoticeSources(MemoryNoticeStorage());
      addTearDown(sources.dispose);
      await sources.initialize();
      final notifications = NotificationService(_Storage());
      addTearDown(notifications.dispose);
      await notifications.initialize();
      final boundary = GlobalKey();
      await tester.pumpWidget(
        NotificationScope(
          service: notifications,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: AppTheme.light,
            home: RepaintBoundary(
              key: boundary,
              child: NoticeFeedPage(sources: sources, api: _noticeApi()),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      if ([390.0, 1207.0].contains(width)) {
        await captureReview(tester, boundary, 'notice-${width.toInt()}');
      }
      expect(
        tester
            .widgetList<ActionChip>(find.byType(ActionChip))
            .map((chip) => (chip.label as Text).data),
        ['전체', '학교', '장학', 'I-Class'],
      );
      await tester.tap(find.byKey(const ValueKey('notice-filter:school')));
      await tester.pumpAndSettle();
      expect(find.text('교수학습개발센터 공지'), findsOneWidget);
      expect(find.text('I-Class 공개 게시글'), findsNothing);
      expect(find.text('공식 장학금 신청 안내'), findsNothing);
      await tester.enterText(
        find.byKey(const ValueKey('notice-search')),
        '찾을 수 없는 공지' * 20,
      );
      await tester.pump();
      expect(find.text('표시할 공지가 없어요.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('notice-search')),
        '학사일정',
      );
      await tester.pump();
      final notice = find.text('공식 학사일정 안내');
      expect(notice, findsOneWidget);
      const launcher = MethodChannel('plugins.flutter.io/url_launcher');
      final messenger = tester.binding.defaultBinaryMessenger;
      final launchRequests = <MethodCall>[];
      messenger.setMockMethodCallHandler(launcher, (call) async {
        launchRequests.add(call);
        return true;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(launcher, null));
      await tester.tap(notice);
      await tester.pumpAndSettle();
      expect(launchRequests.single.method, 'launch');
      expect(
        launchRequests.single.arguments['url'],
        'https://www.inha.ac.kr/school',
      );
      expect(launchRequests.single.arguments['useWebView'], isFalse);
      await tester.enterText(find.byKey(const ValueKey('notice-search')), '');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('notice-filter:all')));
      await tester.pumpAndSettle();
      expect(find.text('공식 장학금 신청 안내'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('notice-filter:iclass')));
      await tester.pumpAndSettle();
      expect(find.text('I-Class 공개 게시글'), findsOneWidget);
      expect(find.text('공식 학사일정 안내'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('게시판 미리보기·오류·필터 생성·기존 공지 유지 너비 $width', (tester) async {
      tester.view.physicalSize = Size(width, width == 390 ? 780 : 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final storage = MemoryNoticeStorage();
      final sources = NoticeSources(storage);
      addTearDown(sources.dispose);
      await sources.initialize();
      final notifications = NotificationService(_Storage());
      addTearDown(notifications.dispose);
      await notifications.initialize();
      final review = GlobalKey();
      await sources.put(
        const NoticeSource(
          id: 'empty',
          name: '수집 대기 게시판',
          color: 0xFF3674BF,
          url: 'https://example.com/empty',
        ),
      );
      final settingsBeforeRegistration = storage.value;
      var customUnavailable = false;
      var boardRequests = 0;
      await tester.pumpWidget(
        RepaintBoundary(
          key: review,
          child: NotificationScope(
            service: notifications,
            child: MaterialApp(
              debugShowCheckedModeBanner: false,
              theme: AppTheme.light,
              home: NoticeFeedPage(
                sources: sources,
                api: _noticeApi(
                  customUnavailable: () {
                    boardRequests++;
                    return customUnavailable;
                  },
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('notice-filter:empty')), findsNothing);
      await tester.tap(find.byTooltip('공지 페이지 추가'));
      await tester.pumpAndSettle();
      expect(find.textContaining('CSS 선택자'), findsNothing);
      expect(find.byType(TextFormField), findsNWidgets(2));
      await captureReview(tester, review, 'notice-register-${width.toInt()}');
      await tester.tap(find.text('공지 미리보기'));
      await tester.pump();
      expect(find.text('페이지 이름을 입력해 주세요.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('notice-source-name')),
        '테스트 게시판',
      );
      final url = find.byKey(const ValueKey('notice-source-url'));
      await tester.enterText(url, 'https://example.com/unlisted');
      await tester.tap(find.text('공지 미리보기'));
      await tester.pumpAndSettle();
      expect(find.text('이 사이트는 아직 수집 대상에 등록되지 않았어요.'), findsOneWidget);
      expect(storage.value, settingsBeforeRegistration);
      await tester.enterText(url, 'https://example.com/new');
      await tester.tap(find.text('공지 미리보기'));
      await tester.pumpAndSettle();
      expect(find.text('실제 공지 미리보기'), findsOneWidget);
      expect(find.text('게시판에서 읽은 실제 형식의 공지'), findsOneWidget);
      await captureReview(tester, review, 'notice-preview-${width.toInt()}');
      await tester.tap(find.text('설정 저장'));
      await tester.pumpAndSettle();
      expect(sources.sources.last.name, '테스트 게시판');
      expect(sources.sources.last.dateSelector, isEmpty);
      expect(storage.value, isNotNull);
      final customChip = find.byKey(
        ValueKey('notice-filter:${sources.sources.last.id}'),
      );
      expect(customChip, findsOneWidget);
      expect(find.byType(ActionChip), findsNWidgets(5));
      expect(find.text('게시판에서 읽은 실제 형식의 공지'), findsOneWidget);
      expect(find.text('공식 학사일정 안내'), findsNothing);
      await tester.tap(find.byKey(const ValueKey('notice-filter:all')));
      await tester.pumpAndSettle();
      expect(find.text('공식 학사일정 안내'), findsOneWidget);
      expect(find.text('게시판에서 읽은 실제 형식의 공지'), findsOneWidget);
      await tester.ensureVisible(customChip);
      await tester.tap(customChip);
      await tester.pumpAndSettle();
      customUnavailable = true;
      final requestsBeforeSettings = boardRequests;
      await tester.tap(find.byTooltip('수집처 설정'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('닫기'));
      await tester.pumpAndSettle();
      expect(boardRequests, requestsBeforeSettings);
      await tester.tap(find.byTooltip('수집처 설정'));
      await tester.pumpAndSettle();
      expect(find.text('공지 페이지 설정'), findsOneWidget);
      expect(find.text('기본 카테고리'), findsOneWidget);
      final manager = find.byType(NoticeSourceManager);
      for (final name in ['학교', '장학', 'I-Class', '테스트 게시판']) {
        expect(
          find.descendant(of: manager, matching: find.text(name)),
          findsOneWidget,
        );
      }
      for (final name in ['전체', '학과', '동아리', '취업지원', '국제교류', '수집 대기 게시판']) {
        expect(
          find.descendant(of: manager, matching: find.text(name)),
          findsNothing,
        );
      }
      await captureReview(tester, review, 'notice-manage-${width.toInt()}');
      final colorButton = find.widgetWithText(OutlinedButton, '색상').first;
      await tester.ensureVisible(colorButton);
      await tester.tap(colorButton);
      await tester.pumpAndSettle();
      expect(find.text('학교 · 색상 변경'), findsOneWidget);
      expect(find.byKey(const ValueKey('notice-category-name')), findsNothing);
      await captureReview(
        tester,
        review,
        'notice-color-editor-${width.toInt()}',
      );
      final color = NoticeSources.colors[1];
      await tester.tap(find.byKey(ValueKey('notice-color-$color')));
      await tester.tap(find.text('저장'));
      await tester.pumpAndSettle();
      expect(sources.sources[1].name, '학교');
      expect(sources.sources[1].color, color);
      final toggle = find.byType(Switch).first;
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(sources.sources[1].enabled, isFalse);
      expect(find.text('일시정지'), findsOneWidget);
      expect(find.text('수집을 일시정지했어요. 기존 공지는 유지됩니다.'), findsOneWidget);
      await tester.tap(find.byTooltip('닫기'));
      await tester.pumpAndSettle();
      expect(boardRequests, requestsBeforeSettings);
      expect(find.textContaining('이전에 가져온 공지를 표시해요.'), findsNothing);
      expect(find.text('게시판에서 읽은 실제 형식의 공지'), findsOneWidget);

      // Pausing keeps cached posts. Resuming triggers just this board's request.
      for (final enabled in [false, true]) {
        await tester.tap(find.byTooltip('수집처 설정'));
        await tester.pumpAndSettle();
        final board = sources.sources.last;
        await sources.put(board.copyWith(enabled: enabled));
        await tester.pumpAndSettle();
        await tester.tap(find.byTooltip('닫기'));
        await tester.pumpAndSettle();
        expect(boardRequests, requestsBeforeSettings + (enabled ? 1 : 0));
      }
      expect(find.textContaining('이전에 가져온 공지를 표시해요.'), findsOneWidget);
      expect(find.text('게시판에서 읽은 실제 형식의 공지'), findsOneWidget);

      expect(tester.takeException(), isNull);
    });
  }
}
