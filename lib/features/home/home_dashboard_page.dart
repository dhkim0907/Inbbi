import 'package:flutter/material.dart';

import '../../core/theme/app_colors.dart';
import '../../core/theme/app_text_styles.dart';
import '../../core/widgets/base_view.dart';
import '../../core/widgets/month_calendar_grid.dart';
import '../../core/widgets/notification_bell_button.dart';
import '../../core/widgets/responsive_card_grid.dart';
import '../../core/widgets/titled_card.dart';
import '../auth/auth_scope.dart';
import '../auth/auth_session_service.dart';
import '../auth/learning_profile.dart';
import '../calendar/calendar_controller.dart';
import '../calendar/calendar_event.dart';
import '../calendar/calendar_event_presentation.dart';
import '../calendar/calendar_scope.dart';
import '../course/course_progress_api.dart';

class _HomeTaskItem {
  const _HomeTaskItem({
    required this.category,
    required this.title,
    required this.meta,
    required this.badgeColor,
    required this.badgeTextColor,
  });

  final String category;
  final String title;
  final String meta;
  final Color badgeColor;
  final Color badgeTextColor;
}

class HomeDashboardPage extends StatefulWidget {
  const HomeDashboardPage({super.key, this.active = true});

  final bool active;

  @override
  State<HomeDashboardPage> createState() => _HomeDashboardPageState();
}

class _HomeDashboardPageState extends State<HomeDashboardPage> {
  static const Color _brandColor = Color(0xFF346CB2);
  static const Color _borderColor = Color(0xFFE5E7EB);
  static const Color _metaColor = Color(0xFF64748B);

  AuthSessionService? _auth;
  Future<LearningProfile?>? _profile;
  Future<CourseProgress?>? _progress;

  static const List<String> _tabs = ['전체', '과제', '강의', '할일'];

  String _selectedTab = _tabs[0];

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final auth = AuthScope.maybeOf(context);
    if (identical(auth, _auth)) return;
    _auth = auth;
    _profile = auth?.fetchProfile();
    _progress = widget.active ? _fetchProgress() : null;
  }

  @override
  void didUpdateWidget(HomeDashboardPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) _progress = _fetchProgress();
  }

  Future<CourseProgress?> _fetchProgress() async {
    final auth = _auth;
    final baseUrl = auth?.baseUrl;
    if (auth == null || baseUrl == null) return null;
    final token = await auth.refreshIfNeeded();
    if (token == null) return null;
    return CourseProgressApi(baseUrl).fetch(token);
  }

  @override
  Widget build(BuildContext context) {
    final calendar = CalendarScope.of(context);
    return FutureBuilder<LearningProfile?>(
      future: _profile,
      builder: (context, snapshot) {
        final profile = snapshot.connectionState == ConnectionState.done
            ? snapshot.data
            : null;
        return FutureBuilder<CourseProgress?>(
          future: _progress,
          builder: (context, progress) {
            final tasks = _HomeTasks(
              calendar.events,
              DateTime.now(),
              progress.connectionState == ConnectionState.done
                  ? progress.data
                  : null,
            );
            return BaseView(
              mobileBuilder: (context) =>
                  _buildMobileBody(profile?.givenName, tasks),
              desktopBuilder: (context) =>
                  _buildDesktopBody(profile?.displayName, calendar, tasks),
            );
          },
        );
      },
    );
  }

  Widget _buildMobileBody(String? name, _HomeTasks tasks) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 24, 20, 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Text(
                name == null ? '안녕하세요' : '안녕하세요, ${name}님',
                style: AppTextStyles.heading1.copyWith(fontSize: 24),
              ),
              const NotificationBellButton(),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            '오늘 마감 ${tasks.dueToday}개 · 오늘 마감 강의 ${tasks.lecturesToday}개',
            style: const TextStyle(fontSize: 14, color: _metaColor),
          ),
          const SizedBox(height: 15),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
            decoration: BoxDecoration(
              color: _brandColor,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '오늘 해야 할 일',
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(height: 6),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.center,
                  children: [
                    Text(
                      '${tasks.dueToday}개',
                      style: const TextStyle(
                        fontSize: 38,
                        fontWeight: FontWeight.bold,
                        color: Colors.white,
                      ),
                    ),
                    const SizedBox(width: 25),
                    const Expanded(
                      child: Text(
                        '마감 임박 항목부터 자동 정렬했어요.',
                        style: TextStyle(fontSize: 13, color: Colors.white70),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 15),
          Row(
            children: _tabs.map((tab) {
              final bool selected = tab == _selectedTab;
              return Padding(
                padding: const EdgeInsets.only(right: 8),
                child: InkWell(
                  borderRadius: BorderRadius.circular(20),
                  onTap: () => setState(() => _selectedTab = tab),
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 18,
                      vertical: 10,
                    ),
                    decoration: BoxDecoration(
                      color: selected ? _brandColor : Colors.white,
                      borderRadius: BorderRadius.circular(20),
                      border: selected ? null : Border.all(color: _borderColor),
                    ),
                    child: Text(
                      tab,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: selected ? Colors.white : AppColors.textPrimary,
                      ),
                    ),
                  ),
                ),
              );
            }).toList(),
          ),
          const SizedBox(height: 16),
          Expanded(
            child: SingleChildScrollView(
              child: _taskCards(tasks, category: _selectedTab),
            ),
          ),
          const SizedBox(height: 12),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: _borderColor),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    const Text(
                      '이번 주 진행률',
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: AppColors.textPrimary,
                      ),
                    ),
                    Text(
                      tasks.progressLabel,
                      style: const TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.bold,
                        color: _brandColor,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: LinearProgressIndicator(
                    value: tasks.weeklyProgress ?? 0,
                    minHeight: 8,
                    backgroundColor: _borderColor,
                    valueColor: const AlwaysStoppedAnimation<Color>(
                      _brandColor,
                    ),
                  ),
                ),
                _OverallProgressDetails(progress: tasks.progress),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildDesktopBody(
    String? name,
    CalendarController calendar,
    _HomeTasks tasks,
  ) {
    final calendarStatus =
        calendar.appLoaded ||
            calendar.courseDeadlinesLoaded ||
            calendar.googleLoaded
        ? '일정 조회됨'
        : '일정 확인 필요';
    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 32, 40, 32),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '오늘의 대시보드',
                    style: TextStyle(
                      fontSize: 28,
                      fontWeight: FontWeight.bold,
                      color: AppColors.textPrimary,
                    ),
                  ),
                  SizedBox(height: 6),
                  Text(
                    '마감 임박 항목부터 자동 정렬했어요.',
                    style: TextStyle(fontSize: 14, color: _metaColor),
                  ),
                ],
              ),
              Row(
                children: [
                  const NotificationBellButton(),
                  const SizedBox(width: 12),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 16,
                      vertical: 10,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: _borderColor),
                    ),
                    child: Text(
                      name == null ? calendarStatus : '$name · $calendarStatus',
                      style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: AppColors.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 28),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: _StatCard(
                  label: '오늘 해야 할 일',
                  value: '${tasks.dueToday}개',
                  valueColor: _brandColor,
                ),
              ),
              const SizedBox(width: 20),
              Expanded(
                child: _StatCard(
                  label: '이번 주 진행률',
                  value: tasks.progressLabel,
                  valueColor: const Color(0xFF16A34A),
                  details: _OverallProgressDetails(progress: tasks.progress),
                ),
              ),
              const SizedBox(width: 20),
              Expanded(
                child: _StatCard(
                  label: '동기화 상태',
                  value: calendar.appLoading || calendar.courseDeadlinesLoading
                      ? '조회 중'
                      : calendarStatus,
                  valueColor: const Color(0xFFD97706),
                ),
              ),
            ],
          ),
          const SizedBox(height: 24),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  flex: 3,
                  child: TitledCard(
                    title: '우선순위 To-Do',
                    child: SingleChildScrollView(
                      child: _taskCards(tasks, columns: 1),
                    ),
                  ),
                ),
                const SizedBox(width: 20),
                Expanded(
                  flex: 2,
                  child: TitledCard(
                    title: '${calendar.month.month}월 캘린더',
                    child: SingleChildScrollView(
                      child: MonthCalendarGrid(
                        month: calendar.month,
                        eventDays: calendar.eventDays,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _taskCards(_HomeTasks tasks, {String category = '전체', int? columns}) {
    final items = tasks.pending.where(
      (event) => category == '전체' || event.category == category,
    );
    if (items.isEmpty) return const Text('표시할 할 일이 없어요.');
    return ResponsiveCardGrid(
      columnsOverride: columns,
      children: [
        for (final event in items)
          _HomeTaskCard(
            item: _HomeTaskItem(
              category: event.category,
              title: event.title,
              meta: CalendarEventPresentation(
                event: event,
                now: tasks.now,
              ).timeLabel,
              badgeColor: const Color(0xFFDBEAFE),
              badgeTextColor: const Color(0xFF2563EB),
            ),
          ),
      ],
    );
  }
}

class _HomeTasks {
  _HomeTasks(List<CalendarEvent> events, this.now, this.progress)
    : items = events
          .where((event) => const {'할일', '과제', '강의'}.contains(event.category))
          .toList();

  final List<CalendarEvent> items;
  final DateTime now;
  final CourseProgress? progress;

  double? get weeklyProgress => progress?.weeklyRatio;

  Iterable<CalendarEvent> get pending =>
      items.where((event) => !event.isCompleted);
  Iterable<CalendarEvent> get _today =>
      pending.where((event) => DateUtils.isSameDay(_dueDate(event), now));
  int get dueToday => _today.length;
  int get lecturesToday =>
      _today.where((event) => event.category == '강의').length;

  String get progressLabel => _percentageLabel(weeklyProgress);

  DateTime _dueDate(CalendarEvent event) {
    if (event.source == CalendarSource.courseDeadline)
      return event.start.toLocal();
    if (!event.allDay) return event.end.toLocal();
    return DateTime(event.end.year, event.end.month, event.end.day - 1);
  }
}

String _percentageLabel(double? ratio) =>
    ratio == null ? '—' : '${(ratio * 100).round()}%';

class _OverallProgressDetails extends StatelessWidget {
  const _OverallProgressDetails({required this.progress});

  final CourseProgress? progress;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: DefaultTextStyle(
        style: const TextStyle(
          fontSize: 13,
          color: _HomeDashboardPageState._metaColor,
        ),
        child: Wrap(
          spacing: 12,
          runSpacing: 4,
          children: [
            Text(
              '전체 강의 이수율 ${_percentageLabel(progress?.overallLectureRatio)}',
            ),
            Text(
              '전체 과제 제출률 ${_percentageLabel(progress?.overallAssignmentRatio)}',
            ),
          ],
        ),
      ),
    );
  }
}

class _StatCard extends StatelessWidget {
  const _StatCard({
    required this.label,
    required this.value,
    required this.valueColor,
    this.details,
  });

  final String label;
  final String value;
  final Color valueColor;
  final Widget? details;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: _HomeDashboardPageState._borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: const TextStyle(
              fontSize: 14,
              fontWeight: FontWeight.w600,
              color: AppColors.textPrimary,
            ),
          ),
          const SizedBox(height: 12),
          Text(
            value,
            style: TextStyle(
              fontSize: 32,
              fontWeight: FontWeight.bold,
              color: valueColor,
            ),
          ),
          if (details != null) details!,
        ],
      ),
    );
  }
}

class _HomeTaskCard extends StatelessWidget {
  const _HomeTaskCard({required this.item});

  final _HomeTaskItem item;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: _HomeDashboardPageState._borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 0),
            decoration: BoxDecoration(
              color: item.badgeColor,
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              item.category,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: item.badgeTextColor,
              ),
            ),
          ),
          const SizedBox(height: 8),
          Text(
            item.title,
            style: const TextStyle(
              fontSize: 15,
              fontWeight: FontWeight.w700,
              color: AppColors.textPrimary,
            ),
          ),
          const SizedBox(height: 3),
          Text(
            item.meta,
            style: const TextStyle(
              fontSize: 13,
              color: _HomeDashboardPageState._metaColor,
            ),
          ),
        ],
      ),
    );
  }
}
