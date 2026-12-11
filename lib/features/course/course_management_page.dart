import 'package:flutter/material.dart';
import '../../core/theme/app_colors.dart';
import '../../core/theme/app_text_styles.dart';
import '../../core/widgets/base_view.dart';
import '../../core/widgets/notification_bell_button.dart';
import '../../core/widgets/responsive_card_grid.dart';
import '../../core/widgets/titled_card.dart';
import '../auth/auth_scope.dart';
import '../auth/auth_session_service.dart';
import '../auth/learning_profile.dart';
import 'course_api.dart';

class CourseManagementPage extends StatefulWidget {
  const CourseManagementPage({super.key, this.active = true});

  final bool active;

  @override
  State<CourseManagementPage> createState() => _CourseManagementPageState();
}

class _CourseManagementPageState extends State<CourseManagementPage> {
  static const Color _brandColor = Color(0xFF346CB2);
  static const Color _borderColor = Color(0xFFE5E7EB);
  static const Color _metaColor = Color(0xFF64748B);

  static const List<String> _tabs = ['전체', '미수강', '과제', '완료'];

  static const String _subtitle = 'I-Class 수강 현황과 과제를 한눈에 확인해요.';

  static const String _syncLabel = '동기화됨';

  // TODO: 실제 오늘 액션 데이터로 교체
  static const List<String> _todayActions = [
    '미수강 강의 1개',
    '오늘 마감 과제 1개',
    '제출 확인 필요 2개',
  ];

  AuthSessionService? _session;
  Future<CourseList?>? _request;
  Future<LearningProfile?>? _profile;
  String _selectedTab = _tabs[0];

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final session = AuthScope.maybeOf(context);
    if (_session != session) {
      _session = session;
      _request = widget.active ? _load() : null;
      _profile = widget.active ? session?.fetchProfile() : null;
    }
  }

  @override
  void didUpdateWidget(CourseManagementPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) {
      _request = _load();
      _profile = _session?.fetchProfile();
    }
  }

  Future<CourseList?> _load() async {
    final session = _session;
    final base = session?.baseUrl;
    if (session == null || base == null) return null;
    final token = await session.refreshIfNeeded();
    if (token == null) return null;
    return CourseApi(base).fetch(token);
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<CourseList?>(
      key: ObjectKey(_request),
      future: _request,
      builder: (context, snapshot) {
        final data = snapshot.data;
        final courses = data?.courses ?? const [];
        final filteredCourses = switch (_selectedTab) {
          '전체' => courses,
          '완료' => courses.where((course) => course.progress == 1).toList(),
          _ => const <Course>[],
        };
        final message = switch (snapshot.connectionState) {
          ConnectionState.waiting => '강의를 불러오는 중이에요.',
          _ when snapshot.hasError => '강의를 불러오지 못했어요.',
          _ when data?.status == 'not_collected' =>
            'I-Class에 다시 로그인하면 강의를 수집해요.',
          _ when data?.status == 'unavailable' => 'I-Class 수강 목록을 확인하지 못했어요.',
          _ when data?.status == 'stale' => '이전에 수집한 강의 목록이에요.',
          _ when _selectedTab == '미수강' || _selectedTab == '과제' =>
            '수강 목록에서는 미수강과 과제 여부를 확인할 수 없어요.',
          _ when filteredCourses.isEmpty => '표시할 강의가 없어요.',
          _ => null,
        };
        return BaseView(
          mobileBuilder: (context) =>
              _buildMobileBody(filteredCourses, message),
          desktopBuilder: (context) =>
              _buildDesktopBody(filteredCourses, message),
        );
      },
    );
  }

  Widget _buildCourseList(
    List<Course> courses,
    String? message, {
    int? columns,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (message != null)
          Text(
            message,
            style: const TextStyle(fontSize: 14, color: _metaColor),
          ),
        if (courses.isNotEmpty)
          ResponsiveCardGrid(
            columnsOverride: columns,
            children: courses
                .map((course) => _CourseCard(course: course))
                .toList(),
          ),
      ],
    );
  }

  Widget _buildTabsRow() {
    return Row(
      children: _tabs.map((tab) {
        final bool selected = tab == _selectedTab;
        return Padding(
          padding: const EdgeInsets.only(right: 8),
          child: InkWell(
            borderRadius: BorderRadius.circular(20),
            onTap: () => setState(() => _selectedTab = tab),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 10),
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
    );
  }

  Widget _buildMobileBody(List<Course> filteredCourses, String? message) {
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, 24, 20, 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Text(
                '강의 관리',
                style: AppTextStyles.heading1.copyWith(fontSize: 28),
              ),
              NotificationBellButton.outlined(),
            ],
          ),
          const SizedBox(height: 4),
          const Text(
            _subtitle,
            style: TextStyle(fontSize: 14, color: _metaColor),
          ),
          const SizedBox(height: 20),
          _buildTabsRow(),
          const SizedBox(height: 20),
          _buildCourseList(filteredCourses, message),
        ],
      ),
    );
  }

  Widget _buildDesktopBody(List<Course> filteredCourses, String? message) {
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
                    '강의 관리',
                    style: TextStyle(
                      fontSize: 28,
                      fontWeight: FontWeight.bold,
                      color: AppColors.textPrimary,
                    ),
                  ),
                  SizedBox(height: 6),
                  Text(
                    _subtitle,
                    style: TextStyle(fontSize: 14, color: _metaColor),
                  ),
                ],
              ),
              Row(
                children: [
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
                    child: FutureBuilder<LearningProfile?>(
                      future: _profile,
                      builder: (context, snapshot) {
                        final name =
                            snapshot.connectionState == ConnectionState.done
                            ? snapshot.data?.displayName
                            : null;
                        return Text(
                          name == null ? _syncLabel : '$name · $_syncLabel',
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                            color: AppColors.textPrimary,
                          ),
                        );
                      },
                    ),
                  ),
                  const SizedBox(width: 12),
                  NotificationBellButton.outlined(),
                ],
              ),
            ],
          ),
          const SizedBox(height: 28),
          _buildTabsRow(),
          const SizedBox(height: 20),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  flex: 3,
                  child: SingleChildScrollView(
                    child: _buildCourseList(
                      filteredCourses,
                      message,
                      columns: 1,
                    ),
                  ),
                ),
                const SizedBox(width: 24),
                Expanded(
                  flex: 2,
                  child: TitledCard(
                    title: '오늘 액션',
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final action in _todayActions)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 14),
                            child: Text(
                              action,
                              style: const TextStyle(
                                fontSize: 14,
                                color: AppColors.textPrimary,
                              ),
                            ),
                          ),
                      ],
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
}

class _CourseCard extends StatelessWidget {
  const _CourseCard({required this.course});

  final Course course;

  @override
  Widget build(BuildContext context) {
    final progress = course.progress;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: _CourseManagementPageState._borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            course.title,
            style: const TextStyle(
              fontSize: 20,
              fontWeight: FontWeight.bold,
              color: AppColors.textPrimary,
            ),
          ),
          const SizedBox(height: 6),
          if (progress == null)
            const Text(
              '진행률 미확인',
              style: TextStyle(
                fontSize: 14,
                color: _CourseManagementPageState._metaColor,
              ),
            )
          else ...[
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: LinearProgressIndicator(
                      value: progress,
                      minHeight: 8,
                      backgroundColor: _CourseManagementPageState._borderColor,
                      valueColor: const AlwaysStoppedAnimation<Color>(
                        _CourseManagementPageState._brandColor,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 16),
                Text(
                  '${(progress * 100).round()}%',
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                    color: _CourseManagementPageState._brandColor,
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
