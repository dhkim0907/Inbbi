import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';
import 'features/notification/realtime/realtime_config.dart';
import 'features/notification/realtime/realtime_scope.dart';
import 'features/notification/realtime/realtime_service.dart';
import 'features/notification/realtime/realtime_transport.dart';
import 'dart:async';
import 'features/notification/push/push_config.dart';
import 'features/notification/push/push_gateway.dart';
import 'features/notification/push/push_service.dart';
import 'features/notification/push/push_scope.dart';
import 'package:flutter/material.dart';
import 'features/notification/notification_scope.dart';
import 'features/notification/notification_service.dart';
import 'core/app_routes.dart';
import 'core/theme/app_theme.dart';
import 'core/widgets/main_tab_shell.dart';
import 'features/splash/splash_page.dart';
import 'features/auth/login_page.dart';
import 'features/auth/auth_scope.dart';
import 'features/auth/auth_session_service.dart';
import 'features/auth/firebase_session_link.dart';
import 'features/calendar/app_calendar_api.dart';
import 'features/calendar/calendar_controller.dart';
import 'features/calendar/calendar_scope.dart';
import 'features/calendar/google_calendar_api.dart';
import 'features/calendar/google_calendar_auth.dart';
import 'features/calendar/google_tasks_service.dart';
import 'features/calendar/google_calendar_server_link.dart';
import 'features/calendar/calendar_event_writer.dart';

Uri? _appApiBaseUrl(String value) {
  final uri = Uri.tryParse(value);
  if (uri == null ||
      uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment ||
      !uri.path.endsWith('/')) {
    return null;
  }
  if (uri.scheme == 'https' ||
      (kDebugMode &&
          uri.scheme == 'http' &&
          (uri.host == 'localhost' || uri.host == '127.0.0.1'))) {
    return uri;
  }
  return null;
}

class InbbiApp extends StatefulWidget {
  const InbbiApp({super.key});

  @override
  State<InbbiApp> createState() => _InbbiAppState();
}

class _InbbiAppState extends State<InbbiApp> with WidgetsBindingObserver {
  late final PushService _push;
  late final NotificationRealtimeService _realtime;
  String? _syncedFcmToken;
  StreamSubscription<List<ConnectivityResult>>? _networkSubscription;
  Set<ConnectivityResult>? _previousNetwork;
  Timer? _networkDebounce;
  Timer? _authRefreshTimer;
  final GlobalKey<NavigatorState> _navigatorKey = GlobalKey<NavigatorState>();
  late final NotificationService _notifications;
  late final CalendarSession _calendarSession;
  late final GoogleSignInCalendarAuth _calendarAuth;
  late final HttpGoogleTasksService _googleTasks;
  late final CalendarController _calendar;
  late final AuthSessionService _auth;
  @override
  void initState() {
    super.initState();
    _notifications = NotificationService(
      LocalNotificationStorage(),
      kindStorage: LocalNotificationKindStorage(),
    )..initialize();
    _calendarSession = CalendarSession();
    _calendarAuth = GoogleSignInCalendarAuth();
    _googleTasks = HttpGoogleTasksService(
      authorize: _calendarAuth.tasksAccessToken,
      authorizeSilently: _calendarAuth.tasksAccessToken,
    );
    const calendarApiUrl = String.fromEnvironment('CALENDAR_API_URL');
    final calendarBaseUrl = _appApiBaseUrl(calendarApiUrl);
    const firebaseApiUrl = String.fromEnvironment('FIREBASE_AUTH_API_URL');
    const firebaseEmulatorHost = String.fromEnvironment(
      'FIREBASE_AUTH_EMULATOR_HOST',
    );
    final firebaseBaseUrl = firebaseApiUrl.isEmpty
        ? calendarBaseUrl
        : _appApiBaseUrl(firebaseApiUrl);
    _auth = AuthSessionService(
      baseUrl: calendarBaseUrl,
      firebase:
          calendarBaseUrl != null &&
              firebaseBaseUrl != null &&
              PushConfig.configured
          ? FirebaseAuthSessionLink(
              api: FirebaseCustomTokenApi(firebaseBaseUrl),
              options: PushConfig.options,
              emulatorHost: firebaseEmulatorHost,
            )
          : null,
    );
    _authRefreshTimer = Timer.periodic(
      const Duration(minutes: 1),
      (_) => unawaited(_refreshAppSession()),
    );
    final appCalendarApi = HttpAppCalendarApi(
      baseUrl: calendarBaseUrl,
      session: _calendarSession,
    );
    _calendar = CalendarController(
      fetchCourseDeadlines: appCalendarApi.fetchCourseDeadlines,
      appApi: appCalendarApi,
      session: _calendarSession,
      googleAuth: _calendarAuth,
      googleTasks: _googleTasks,
      onGoogleLinked: _notifyGoogleLinked,
      googleApi: HttpGoogleCalendarApi(),
      appWriter: HttpAppCalendarEventWriter(baseUrl: calendarBaseUrl),
      appOnlyWriter: HttpAppCalendarEventWriter(
        baseUrl: calendarBaseUrl,
        appOnly: true,
      ),
      googleWriter: HttpGoogleCalendarEventWriter(),
      serverLink:
          !kIsWeb &&
              const bool.fromEnvironment(
                'GOOGLE_CALENDAR_SERVER_LINK',
                defaultValue: true,
              )
          ? HttpGoogleCalendarServerLink(
              baseUrl: calendarBaseUrl,
              session: _calendarSession,
            )
          : null,
    )..initialize();
    WidgetsBinding.instance.addObserver(this);
    _push = PushService(
      gateway: FirebasePushGateway(),
      notifications: _notifications,
      preferences: LocalPushPreferences(),
      configured: PushConfig.configured && firebaseEmulatorHost.isEmpty,
    );
    _realtime = NotificationRealtimeService(
      url: Uri.parse(
        RealtimeConfig.configured
            ? RealtimeConfig.socketUrl
            : 'wss://localhost.invalid/ws',
      ),
      api: HttpNotificationApi(
        Uri.parse(
          RealtimeConfig.configured
              ? RealtimeConfig.apiUrl
              : 'https://localhost.invalid/',
        ),
      ),
      notifications: _notifications,
      cursorStore: LocalNotificationCursorStore(),
      openSocket: ChannelNotificationSocket.new,
    );
    _push.addListener(_syncPushToken);
    _networkSubscription = Connectivity().onConnectivityChanged.listen((
      results,
    ) {
      final next = results.toSet();
      final previous = _previousNetwork;
      _previousNetwork = next;
      if (previous == null ||
          setEquals(previous, next) ||
          next.contains(ConnectivityResult.none)) {
        return;
      }
      _networkDebounce?.cancel();
      _networkDebounce = Timer(const Duration(milliseconds: 500), () {
        if (_realtime.active) unawaited(_realtime.reconnect());
      });
    });
    unawaited(_push.initialize());
  }

  void _notifyGoogleLinked() {
    const title = 'Google Calendar 연동 완료';
    final now = DateTime.now();
    unawaited(
      _notifications.receive(
        AppNotification(
          id: 'google-calendar-linked-${now.microsecondsSinceEpoch}',
          title: title,
          body: '캘린더 탭에서 Google 일정을 확인할 수 있어요.',
          kind: NotificationKind.other,
          eventType: 'schedule.google_linked',
          createdAt: now,
        ),
      ),
    );
    final context = _navigatorKey.currentContext;
    if (context != null) {
      ScaffoldMessenger.maybeOf(
        context,
      )?.showSnackBar(const SnackBar(content: Text(title)));
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _networkDebounce?.cancel();
    _authRefreshTimer?.cancel();
    unawaited(_networkSubscription?.cancel());
    _push.removeListener(_syncPushToken);
    _realtime.dispose();
    _push.dispose();
    _notifications.dispose();
    _calendar.dispose();
    _googleTasks.close();
    _calendarAuth.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(_refreshAppSession());
      _realtime.resume();
      unawaited(_push.resume());
      unawaited(_calendar.refresh());
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive) {
      unawaited(_realtime.suspend());
    }
  }

  void _syncPushToken() {
    final token = _push.currentToken;
    if (token == _syncedFcmToken) return;
    _syncedFcmToken = token;
    unawaited(_realtime.updateFcmToken(token));
  }

  Future<void> _refreshAppSession() async {
    final previous = _auth.accessToken;
    if (previous == null) return;
    try {
      final current = await _auth.refreshIfNeeded();
      if (current == previous) return;
      _calendar.setAppToken(current);
      if (current == null) {
        await _realtime.stop();
        _navigatorKey.currentState?.pushNamedAndRemoveUntil(
          AppRoutes.login,
          (route) => false,
        );
      } else {
        await _realtime.refreshCredentials(current);
      }
    } catch (_) {
      // Keep the session so a later network retry can restore it.
    }
  }

  @override
  Widget build(BuildContext context) {
    return AuthScope(
      service: _auth,
      child: CalendarScope(
        controller: _calendar,
        child: NotificationScope(
          service: _notifications,
          child: PushScope(
            service: _push,
            child: RealtimeScope(
              service: _realtime,
              child: MaterialApp(
                navigatorKey: _navigatorKey,
                title: '인삐',
                debugShowCheckedModeBanner: false,
                theme: AppTheme.light,
                initialRoute: AppRoutes.splash,
                routes: {
                  AppRoutes.splash: (context) => const SplashPage(),
                  AppRoutes.login: (context) => const LoginPage(),
                  AppRoutes.home: (context) =>
                      const MainTabShell(initialIndex: 0),
                  AppRoutes.calendar: (context) =>
                      const MainTabShell(initialIndex: 1),
                  AppRoutes.noticeFeed: (context) =>
                      const MainTabShell(initialIndex: 2),
                  AppRoutes.course: (context) =>
                      const MainTabShell(initialIndex: 3),
                  AppRoutes.notification: (context) =>
                      const MainTabShell(initialIndex: 5),
                  AppRoutes.settings: (context) =>
                      const MainTabShell(initialIndex: 4),
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}
