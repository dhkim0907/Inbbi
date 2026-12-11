import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/app_routes.dart';
import '../../core/theme/app_colors.dart';
import '../../core/theme/app_text_styles.dart';
import '../../core/widgets/base_view.dart';
import '../../core/widgets/notification_bell_button.dart';
import '../auth/auth_scope.dart';
import '../auth/auth_session_service.dart';
import '../auth/learning_profile.dart';
import '../calendar/calendar_scope.dart';
import '../notification/push/push_scope.dart';
import '../notification/push/push_settings_card.dart';
import '../notification/realtime/realtime_scope.dart';

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key, this.active = true});

  final bool active;

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  static const Color _brandColor = Color(0xFF346CB2);
  static const Color _borderColor = Color(0xFFE5E7EB);
  static const Color _metaColor = Color(0xFF64748B);
  static const Color _linkedColor = Color(0xFF16A34A);

  static const String _subtitle = '포털·I-Class·캘린더 연동 상태와 알림을 관리해요.';

  AuthSessionService? _auth;
  Future<LearningProfile?>? _profile;

  // TODO: 실제 동기화 상태로 교체
  static const String _syncLabel = '동기화됨';

  bool _portalLinked = true;
  bool _iClassLinked = true;
  bool _dueDateAlertEnabled = true;

  Widget _buildStatusRow({
    required String label,
    required bool linked,
    required String onLabel,
    required String offLabel,
    VoidCallback? onTap,
    Widget? trailing,
    Color linkedColor = _linkedColor,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 18),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: _borderColor),
          ),
          child: LayoutBuilder(
            builder: (context, constraints) {
              final title = Text(
                label,
                style: const TextStyle(
                  fontSize: 15,
                  color: AppColors.textPrimary,
                ),
              );
              final action =
                  trailing ??
                  Text(
                    linked ? onLabel : offLabel,
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: linked ? linkedColor : _brandColor,
                    ),
                  );
              if (trailing != null && constraints.maxWidth < 440) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [title, const SizedBox(height: 12), action],
                );
              }
              return Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Flexible(child: title),
                  const SizedBox(width: 8),
                  action,
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  Widget _buildActionRow({required String label, required VoidCallback onTap}) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 18),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: _borderColor),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                label,
                style: const TextStyle(
                  fontSize: 15,
                  color: AppColors.textPrimary,
                ),
              ),
              const Icon(Icons.chevron_right, size: 20, color: _metaColor),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _handleGoogleCalendarTap() async {
    final calendar = CalendarScope.of(context);
    if (calendar.serverLinked || calendar.googleAccount != null) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Google Calendar 연동 해제'),
          content: const Text('Google Calendar 연동을 해제할까요?'),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('취소'),
            ),
            TextButton(
              onPressed: () => Navigator.of(context).pop(true),
              style: TextButton.styleFrom(foregroundColor: AppColors.error),
              child: const Text('해제'),
            ),
          ],
        ),
      );
      if (!mounted || confirmed != true) return;

      if (calendar.serverLinked) {
        try {
          await calendar.disconnectGoogleFromServer();
        } catch (_) {
          if (!mounted) return;
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('일정 서버의 Google 연결을 해제하지 못했어요.')),
          );
          return;
        }
      }
      await calendar.disconnectGoogle();
      return;
    }
    if (!calendar.googleAuth.configured) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Google OAuth 클라이언트 설정이 필요해요.')),
      );
      return;
    }
    await calendar.connectGoogle();
  }

  Future<void> _handleAutoLoginReset() async {
    final calendar = CalendarScope.of(context);
    calendar.setAppToken(null);
    await calendar.disconnectGoogle();
    if (!mounted) return;
    final realtime = RealtimeScope.maybeOf(context);
    await realtime?.stop();
    if (!mounted) return;
    final push = PushScope.maybeOf(context);
    if (push != null && push.enabled) {
      if (push.busy) return;
      await push.setEnabled(false);
      if (!mounted) return;
      if (push.error != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('알림 연결을 해제하지 못했어요. 다시 시도해 주세요.')),
        );
        return;
      }
    }
    if (!mounted) return;
    try {
      await AuthScope.of(context).logout();
    } catch (_) {
      // The local token is cleared even if the server is unavailable.
    }
    if (!mounted) return;
    Navigator.of(
      context,
    ).pushNamedAndRemoveUntil(AppRoutes.login, (route) => false);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final auth = AuthScope.maybeOf(context);
    if (identical(auth, _auth)) return;
    _auth = auth;
    _profile = widget.active ? auth?.fetchProfile() : null;
  }

  @override
  void didUpdateWidget(SettingsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) _profile = _auth?.fetchProfile();
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<LearningProfile?>(
      future: _profile,
      builder: (context, snapshot) {
        final loading = snapshot.connectionState == ConnectionState.waiting;
        final profile = loading ? null : snapshot.data;
        return BaseView(
          mobileBuilder: (context) => _buildMobileBody(profile, loading),
          desktopBuilder: (context) => _buildDesktopBody(profile, loading),
        );
      },
    );
  }

  Widget _buildMobileBody(LearningProfile? profile, bool loading) {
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
                '마이 / 설정',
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
          ..._buildSettingsContent(
            profile,
            loading,
            avatarName: profile?.givenName,
          ),
        ],
      ),
    );
  }

  Widget _buildDesktopBody(LearningProfile? profile, bool loading) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(40, 32, 40, 32),
      child: SingleChildScrollView(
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
                      '마이 / 설정',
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
                      child: Text(
                        profile?.displayName == null
                            ? _syncLabel
                            : '${profile!.displayName} · $_syncLabel',
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: AppColors.textPrimary,
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    NotificationBellButton.outlined(),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 28),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: _buildSettingsContent(
                  profile,
                  loading,
                  avatarName: profile?.displayName,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _buildSettingsContent(
    LearningProfile? profile,
    bool loading, {
    required String? avatarName,
  }) {
    final department = profile?.department;
    final grade = profile?.grade;
    final affiliation = [
      if (department != null) department,
      if (grade != null) '${grade}학년',
    ].join(' · ');
    return [
      Container(
        width: double.infinity,
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _borderColor),
        ),
        child: Row(
          children: [
            Container(
              width: 56,
              height: 56,
              alignment: Alignment.center,
              decoration: const BoxDecoration(
                color: _brandColor,
                shape: BoxShape.circle,
              ),
              padding: const EdgeInsets.all(6),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  avatarName ?? '—',
                  maxLines: 1,
                  style: const TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.bold,
                    color: Colors.white,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    profile?.displayName ?? (loading ? '프로필 조회 중' : '이름 미확인'),
                    style: const TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.bold,
                      color: AppColors.textPrimary,
                    ),
                  ),
                  if (!loading) ...[
                    const SizedBox(height: 2),
                    Text(
                      affiliation.isEmpty ? '소속 미확인' : affiliation,
                      style: const TextStyle(fontSize: 13, color: _metaColor),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
      const SizedBox(height: 20),
      _buildStatusRow(
        label: '인하대 포털 연동 상태',
        linked: _portalLinked,
        onLabel: '연동됨',
        offLabel: '연동 안 됨',
        onTap: () => setState(() => _portalLinked = !_portalLinked),
      ),
      _buildStatusRow(
        label: 'I-Class 연동 상태',
        linked: _iClassLinked,
        onLabel: '연동됨',
        offLabel: '연동 안 됨',
        onTap: () => setState(() => _iClassLinked = !_iClassLinked),
      ),
      Builder(
        builder: (context) {
          final calendar = CalendarScope.of(context);
          final linked = calendar.serverConnectionAvailable
              ? calendar.serverLinked
              : calendar.googleAccount != null;
          final needsServerLink =
              calendar.serverConnectionAvailable &&
              !calendar.serverLinked &&
              calendar.googleAccount != null;
          final needsAuthorization =
              !calendar.serverConnectionAvailable &&
              calendar.googleAccount != null &&
              calendar.googleAuthorizationRequired;
          Widget? action;
          if (needsServerLink) {
            action = TextButton(
              onPressed: calendar.serverLinkBusy
                  ? null
                  : calendar.connectGoogleToServer,
              child: const Text('Google 연결 계속'),
            );
          } else if (needsAuthorization) {
            action = TextButton(
              onPressed: calendar.authorizeGoogle,
              child: const Text('일정·할 일 권한 허용'),
            );
          } else if (!linked && kIsWeb && calendar.googleAuth.configured) {
            action = TextButton(
              onPressed: calendar.googleReady ? calendar.connectGoogle : null,
              child: const Text('Google Calendar 연결'),
            );
          }
          return _buildStatusRow(
            label: 'Google Calendar 연동',
            linked: linked,
            onLabel: '해제',
            linkedColor: AppColors.error,
            offLabel: calendar.googleAuth.configured ? '눌러서 연결' : 'OAuth 설정 필요',
            onTap:
                linked || (!kIsWeb && !needsServerLink && !needsAuthorization)
                ? _handleGoogleCalendarTap
                : null,
            trailing: action,
          );
        },
      ),
      Builder(
        builder: (context) {
          final calendar = CalendarScope.of(context);
          if (calendar.googleError == null) {
            return const SizedBox.shrink();
          }
          return Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Text(
              calendar.googleError!,
              style: const TextStyle(color: AppColors.error),
            ),
          );
        },
      ),
      Builder(
        builder: (context) {
          final calendar = CalendarScope.of(context);
          if (calendar.serverLinkError == null ||
              !calendar.serverConnectionAvailable) {
            return const SizedBox.shrink();
          }
          return Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Text(
              calendar.serverLinkError!,
              style: const TextStyle(color: AppColors.error),
            ),
          );
        },
      ),
      _buildStatusRow(
        label: '과제 마감 알림 24시간 전',
        linked: _dueDateAlertEnabled,
        onLabel: '켜짐',
        offLabel: '꺼짐',
        onTap: () =>
            setState(() => _dueDateAlertEnabled = !_dueDateAlertEnabled),
      ),
      const PushSettingsCard(),
      _buildActionRow(label: '로그인 해제', onTap: _handleAutoLoginReset),
    ];
  }
}
