import 'dart:async';

import 'package:flutter/foundation.dart';

import 'app_calendar_api.dart';
import 'calendar_event.dart';
import 'calendar_event_draft.dart';
import 'calendar_event_writer.dart';
import 'google_calendar_api.dart';
import 'google_calendar_auth.dart';
import 'google_calendar_server_link.dart';
import 'google_tasks_service.dart';

class CalendarController extends ChangeNotifier {
  CalendarController({
    required this.appApi,
    required this.session,
    required this.googleAuth,
    required this.googleApi,
    this.serverLink,
    this.appWriter,
    this.appOnlyWriter,
    this.googleWriter,
    this.sampleEvents,
    this.googleTasks,
    this.fetchCourseDeadlines,
  });

  final AppCalendarApi appApi;
  final CalendarSession session;
  final GoogleCalendarAuth googleAuth;
  final GoogleCalendarApi googleApi;
  final GoogleCalendarServerLink? serverLink;
  final CalendarEventWriter? appWriter;
  final CalendarEventWriter? appOnlyWriter;
  final CalendarEventWriter? googleWriter;
  final GoogleTasksService? googleTasks;
  final Future<List<CalendarEvent>> Function()? fetchCourseDeadlines;
  final List<CalendarEvent> Function(DateTime month)? sampleEvents;
  StreamSubscription<GoogleCalendarAccount?>? _accountSubscription;
  final Map<String, CalendarEvent> _editedSamples = {};
  final Set<String> _deletedSamples = {};
  List<CalendarEvent> _appEvents = [];
  List<CalendarEvent>? _courseDeadlines;
  int _deadlineRequest = 0;
  bool get courseDeadlinesLoaded => _courseDeadlines != null;
  bool courseDeadlinesLoading = false;
  bool courseDeadlinesFailed = false;
  List<CalendarEvent> _googleEvents = [];
  List<CalendarEvent> _tasks = [];
  int _tasksRequest = 0;
  bool tasksLoading = false;
  bool tasksFailed = false;
  DateTime month = DateTime(DateTime.now().year, DateTime.now().month, 1);
  GoogleCalendarAccount? googleAccount;
  bool appLoading = false;
  bool appLoaded = false;
  bool googleLoading = false;
  bool googleLoaded = false;
  int googleReceivedCount = 0;
  bool googleAuthorizationRequired = false;
  bool googleReady = false;
  String? appError;
  String? googleError;
  String? serverLinkError;
  bool serverLinkBusy = false;
  bool serverLinked = false;
  bool get serverConnectionAvailable =>
      session.token != null && serverLink?.configured == true;
  int _generation = 0;
  int _appRequest = 0;
  int _googleRequest = 0;
  bool _disposed = false;

  List<CalendarEvent> get events => [
    ...?sampleEvents
        ?.call(month)
        .where(
          (event) =>
              !_editedSamples.containsKey(event.id) &&
              !_deletedSamples.contains(event.id),
        ),
    ..._editedSamples.values.where((event) => event.overlapsMonth(month)),
    ..._tasks.where((event) => event.overlapsMonth(month)),
    ..._appEvents.where(
      (event) =>
          (_courseDeadlines == null ||
              event.source != CalendarSource.courseDeadline) &&
          event.overlapsMonth(month),
    ),
    ...?_courseDeadlines?.where((event) => event.overlapsMonth(month)),
    if (!serverLinked)
      ..._googleEvents.where((event) => event.overlapsMonth(month)),
  ]..sort((a, b) => a.start.compareTo(b.start));

  Set<int> get eventDays => {
    for (
      var day = 1;
      day <= DateTime(month.year, month.month + 1, 0).day;
      day++
    )
      if (events.any(
        (event) => event.occursOn(DateTime(month.year, month.month, day)),
      ))
        day,
  };

  int get googleEventCount =>
      _googleEvents.where((event) => event.overlapsMonth(month)).length;

  void _emit() {
    if (!_disposed) notifyListeners();
  }

  Future<void> initialize() async {
    _accountSubscription ??= googleAuth.changes.listen((value) {
      if (!_setGoogleAccount(value)) return;
      if (value != null) {
        unawaited(refreshTasks());
        if (serverConnectionAvailable) {
          unawaited(connectGoogleToServer());
        } else {
          unawaited(refreshGoogle());
        }
      }
    });
    await Future.wait([refreshApp(), refreshCourseDeadlines()]);
    try {
      final restored = await googleAuth.restore();
      googleReady = true;
      if (restored != null && _setGoogleAccount(restored)) {
        await Future.wait([refreshGoogle(), refreshTasks()]);
      }
    } catch (_) {
      googleReady = true;
      googleError = 'Google 계정을 복원하지 못했어요.';
      _emit();
    }
  }

  bool _setGoogleAccount(GoogleCalendarAccount? account) {
    if (account?.id == googleAccount?.id) return false;
    _resetTasks();
    _googleRequest++;
    googleAccount = account;
    _googleEvents = [];
    googleLoading = false;
    googleLoaded = false;
    googleReceivedCount = 0;
    googleError = null;
    googleAuthorizationRequired = account != null;
    _emit();
    return true;
  }

  Future<void> setMonth(DateTime value) async {
    month = DateTime(value.year, value.month, 1);
    _generation++;
    _appEvents = [];
    _googleEvents = [];
    _resetTasks();
    googleLoaded = false;
    googleReceivedCount = 0;
    _emit();
    await Future.wait([refreshApp(), refreshGoogle(), refreshTasks()]);
  }

  Future<void> refresh() async {
    await Future.wait([
      refreshApp(),
      refreshGoogle(),
      refreshTasks(),
      refreshCourseDeadlines(),
    ]);
  }

  Future<void> refreshCourseDeadlines() async {
    final fetch = fetchCourseDeadlines;
    if (fetch == null || session.token == null) return;
    final request = ++_deadlineRequest;
    bool isCurrent() => !_disposed && request == _deadlineRequest;
    courseDeadlinesLoading = true;
    courseDeadlinesFailed = false;
    _emit();
    try {
      final deadlines = await fetch();
      if (isCurrent()) _courseDeadlines = deadlines;
    } catch (_) {
      if (isCurrent()) courseDeadlinesFailed = true;
    } finally {
      if (isCurrent()) {
        courseDeadlinesLoading = false;
        _emit();
      }
    }
  }

  void _resetTasks() {
    _tasksRequest++;
    _tasks = [];
    tasksLoading = false;
    tasksFailed = false;
  }

  Future<void> refreshTasks() async {
    final service = googleTasks;
    final account = googleAccount;
    if (service == null || account == null) return;
    final requestMonth = month;
    final request = ++_tasksRequest;
    bool isCurrent() =>
        !_disposed &&
        request == _tasksRequest &&
        requestMonth == month &&
        googleAccount?.id == account.id;
    tasksLoading = true;
    tasksFailed = false;
    _emit();
    try {
      final tasks = await service.fetchMonth(requestMonth);
      if (isCurrent()) _tasks = tasks;
    } catch (_) {
      if (isCurrent()) tasksFailed = true;
    } finally {
      if (isCurrent()) {
        tasksLoading = false;
        _emit();
      }
    }
  }

  Future<void> toggleTaskCompletion(CalendarEvent task) async {
    final service = googleTasks ?? (throw const CalendarUnavailable());
    final account = googleAccount;
    await service.setCompleted(task.id, !task.isCompleted);
    if (googleAccount?.id == account?.id) await refreshTasks();
  }

  Future<CalendarEvent> createEvent(CalendarEventDraft draft) async {
    if (draft.saveTarget == CalendarSaveTarget.googleCalendar) {
      return createGoogleEvent(draft);
    }
    final writer = appOnlyWriter;
    if (writer == null) throw const CalendarUnavailable();
    final result = await writer.create(draft, _appToken);
    await refreshApp();
    return result;
  }

  /// Creates an event on the connected user's primary Google calendar.
  Future<CalendarEvent> createGoogleEvent(CalendarEventDraft draft) async {
    final result = serverLinked
        ? await _serverWriter.create(draft, _appToken)
        : await _directWriter.create(draft, await _googleToken);
    await refresh();
    return result;
  }

  /// [eventId] must come from this calendar's Google/server event list.
  Future<CalendarEvent> updateGoogleEvent(
    String eventId,
    CalendarEventDraft draft,
  ) async {
    final result = serverLinked
        ? await _serverWriter.update(eventId, draft, _appToken)
        : await _directWriter.update(eventId, draft, await _googleToken);
    await refresh();
    return result;
  }

  Future<CalendarEvent> updateEvent(
    CalendarEvent event,
    CalendarEventDraft draft,
  ) async {
    if (event.source == CalendarSource.googleTasks) {
      final service = googleTasks ?? (throw const CalendarUnavailable());
      final account = googleAccount;
      final updated = await service.update(
        event.id,
        title: draft.title,
        date: draft.start,
        notes: draft.memo,
      );
      if (googleAccount?.id == account?.id) {
        _tasks = [
          for (final task in _tasks)
            if (task.id == event.id) updated else task,
        ];
        await refreshTasks();
      }
      return updated;
    }
    if (event.id.startsWith('sample:') && sampleEvents != null) {
      final updated = CalendarEvent(
        id: event.id,
        source: event.source,
        calendarId: event.calendarId,
        title: draft.title,
        category: draft.category,
        start: draft.allDay
            ? DateTime.utc(draft.start.year, draft.start.month, draft.start.day)
            : draft.start,
        end: draft.allDay
            ? DateTime.utc(draft.end.year, draft.end.month, draft.end.day)
            : draft.end,
        allDay: draft.allDay,
        isCompleted: event.isCompleted,
        location: draft.location,
        memo: draft.memo,
      );
      _editedSamples[event.id] = updated;
      _emit();
      return updated;
    }
    final writer = _writerFor(event);
    final token = event.source == CalendarSource.google
        ? await _googleToken
        : _appToken;
    final updated = await writer.update(event.id, draft, token);
    _appEvents = [
      for (final item in _appEvents)
        if (item.id == event.id) updated else item,
    ];
    _googleEvents = [
      for (final item in _googleEvents)
        if (item.id == event.id) updated else item,
    ];
    _emit();
    await refresh();
    return updated;
  }

  Future<void> deleteEvent(CalendarEvent event) async {
    if (event.source == CalendarSource.googleTasks) {
      final service = googleTasks ?? (throw const CalendarUnavailable());
      final account = googleAccount;
      await service.delete(event.id);
      if (googleAccount?.id == account?.id) {
        _tasks = _tasks.where((task) => task.id != event.id).toList();
        await refreshTasks();
      }
      return;
    }
    if (event.id.startsWith('sample:') && sampleEvents != null) {
      _editedSamples.remove(event.id);
      _deletedSamples.add(event.id);
      _emit();
      return;
    }
    final writer = _writerFor(event);
    final token = event.source == CalendarSource.google
        ? await _googleToken
        : _appToken;
    await writer.delete(event.id, token);
    _appEvents = _appEvents.where((item) => item.id != event.id).toList();
    _googleEvents = _googleEvents.where((item) => item.id != event.id).toList();
    _emit();
    await refresh();
  }

  CalendarEventWriter _writerFor(CalendarEvent event) {
    if (event.source == CalendarSource.courseDeadline) {
      throw const CalendarUnavailable();
    }
    if (event.source == CalendarSource.google) return _directWriter;
    if (event.calendarId == 'primary') return _serverWriter;
    if (event.calendarId != null) throw const CalendarUnavailable();
    return appOnlyWriter ?? (throw const CalendarUnavailable());
  }

  CalendarEventWriter get _serverWriter =>
      appWriter ?? (throw const CalendarUnavailable());
  CalendarEventWriter get _directWriter =>
      googleWriter ?? (throw const CalendarUnavailable());
  String get _appToken => session.token ?? (throw const CalendarAuthRequired());
  Future<String> get _googleToken async =>
      await googleAuth.accessToken() ??
      (throw const GoogleCalendarAuthRequired());

  Future<void> refreshApp() async {
    final requestMonth = month;
    final generation = _generation;
    final request = ++_appRequest;
    bool isCurrent() =>
        !_disposed && generation == _generation && request == _appRequest;
    appLoading = true;
    appError = null;
    _emit();
    try {
      final fetched = await appApi.fetchMonth(requestMonth);
      if (isCurrent()) {
        _appEvents = fetched;
        appLoaded = true;
      }
    } on CalendarUnavailable {
      if (isCurrent()) appLoaded = false;
    } on CalendarAuthRequired {
      if (isCurrent()) appError = '일정 서버 로그인이 필요해요.';
    } catch (_) {
      if (isCurrent()) appError = '서버 일정을 불러오지 못했어요. 다시 시도해 주세요.';
    } finally {
      if (isCurrent()) {
        appLoading = false;
        _emit();
      }
    }
  }

  Future<void> refreshGoogle({bool interactive = false}) async {
    if (serverLinked) return;
    final account = googleAccount;
    if (account == null) return;
    final requestMonth = month;
    final request = ++_googleRequest;
    bool isCurrent() =>
        !_disposed &&
        request == _googleRequest &&
        requestMonth == month &&
        googleAccount?.id == account.id;
    googleLoading = true;
    googleError = null;
    _emit();
    try {
      final token = await googleAuth.accessToken(interactive: interactive);
      if (!isCurrent() || serverLinked) return;
      if (token == null) {
        googleAuthorizationRequired = true;
        return;
      }
      googleAuthorizationRequired = false;
      final fetched = await googleApi.fetchMonth(requestMonth, token);
      if (isCurrent() && !serverLinked) {
        _googleEvents = fetched.events;
        googleReceivedCount = fetched.receivedCount;
        googleLoaded = true;
        if (fetched.receivedCount > 0 && fetched.events.isEmpty) {
          googleError = 'Google에서 일정을 받았지만 날짜 형식을 읽지 못했어요.';
        }
      }
    } on GoogleCalendarAuthRequired {
      if (!isCurrent() || serverLinked) return;
      googleAuthorizationRequired = true;
      googleError = 'Google 일정 권한이 만료되었어요.';
    } on GoogleCalendarAccessDenied {
      if (!isCurrent() || serverLinked) return;
      googleError =
          'Google 일정 접근이 거부됐어요(403). Calendar API와 OAuth 동의 설정을 확인해 주세요.';
    } catch (_) {
      if (isCurrent() && !serverLinked) {
        googleError = 'Google 일정을 불러오지 못했어요. 서버 일정은 계속 표시해요.';
      }
    } finally {
      if (isCurrent()) {
        googleLoading = false;
        _emit();
      }
    }
  }

  void setAppToken(String? token) {
    session.setToken(token);
    _deadlineRequest++;
    _courseDeadlines = null;
    courseDeadlinesLoading = false;
    courseDeadlinesFailed = false;
    _generation++;
    _appEvents = [];
    appLoaded = false;
    serverLinked = false;
    _emit();
    unawaited(_refreshServerLinkThenEvents());
    unawaited(refreshCourseDeadlines());
  }

  Future<void> _refreshServerLinkThenEvents() async {
    final link = serverLink;
    if (link != null && link.configured && session.token != null) {
      try {
        serverLinked = await link.isConnected();
      } catch (_) {
        serverLinkError = '일정 서버 연결 상태를 확인하지 못했어요.';
      }
      _emit();
    }
    await refreshApp();
  }

  Future<void> connectGoogle() async {
    googleError = null;
    _emit();
    try {
      final account = await googleAuth.connect();
      if (account == null) return;
      if (_setGoogleAccount(account)) unawaited(refreshTasks());
      if (!kIsWeb && serverConnectionAvailable && !serverLinked) {
        await connectGoogleToServer();
      }
      if (!serverConnectionAvailable && !kIsWeb) await authorizeGoogle();
    } catch (_) {
      googleError = 'Google 계정을 연결하지 못했어요.';
      _emit();
    }
  }

  Future<void> authorizeGoogle() => refreshGoogle(interactive: true);

  /// Call from a user gesture after app authentication is available.
  Future<void> connectGoogleToServer() async {
    final link = serverLink;
    if (link == null || !link.configured || session.token == null) {
      serverLinkError = '일정 서버 로그인이 필요해요.';
      _emit();
      return;
    }
    if (googleAccount == null || serverLinkBusy) return;
    serverLinkBusy = true;
    serverLinkError = null;
    _emit();
    try {
      final code = await googleAuth.serverAuthorizationCode();
      if (code == null) {
        serverLinkError = 'Google 서버 연결 권한을 받지 못했어요. 다시 시도해 주세요.';
        return;
      }
      await link.connect(code);
      serverLinked = true;
      googleAuthorizationRequired = false;
      await refreshApp();
    } on GoogleServerLinkAuthRequired {
      serverLinkError = '일정 서버 로그인이 필요해요.';
    } catch (_) {
      serverLinkError = 'Google 계정을 일정 서버에 연결하지 못했어요.';
    } finally {
      serverLinkBusy = false;
      _emit();
    }
  }

  Future<void> disconnectGoogleFromServer() async {
    final link = serverLink;
    if (link == null || !link.configured || session.token == null) return;
    await link.disconnect();
    serverLinked = false;
    _appEvents = [];
    _emit();
    await Future.wait([refreshApp(), refreshGoogle()]);
  }

  Future<void> disconnectGoogle() async {
    try {
      await googleAuth.disconnect();
      _setGoogleAccount(null);
    } catch (_) {
      googleError = 'Google 연결을 해제하지 못했어요.';
      _emit();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(_accountSubscription?.cancel());
    super.dispose();
  }
}
