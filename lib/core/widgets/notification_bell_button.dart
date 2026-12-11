import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../features/notification/notification_scope.dart';
import '../theme/app_colors.dart';

class NotificationBellButton extends StatelessWidget {
  const NotificationBellButton({super.key, this.icon, this.backgroundColor})
    : _outlined = false;
  NotificationBellButton.outlined({super.key})
    : _outlined = true,
      backgroundColor = null,
      icon = SizedBox.square(
        dimension: 19,
        child: SvgPicture.asset(
          'assets/icons/notice/bell.svg',
          colorFilter: const ColorFilter.mode(
            Color(0xFF346CB2),
            BlendMode.srcIn,
          ),
          excludeFromSemantics: true,
        ),
      );

  final bool _outlined;
  final Widget? icon;
  final Color? backgroundColor;
  @override
  Widget build(BuildContext context) {
    final count = NotificationScope.of(context).unreadCount;
    final tooltip = '알림, 읽지 않은 알림 $count개';
    void openNotifications() => NotificationNavigation.open(context, 5);
    final badgedIcon = Badge(
      isLabelVisible: count > 0,
      label: Text(count > 99 ? '99+' : '$count'),
      child: icon ?? const Icon(Icons.notifications),
    );
    if (_outlined) {
      return IconButton.outlined(
        tooltip: tooltip,
        style: IconButton.styleFrom(
          backgroundColor: AppColors.surface,
          foregroundColor: const Color(0xFF346CB2),
          side: const BorderSide(color: Color(0xFFE5E7EB)),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
          ),
        ),
        onPressed: openNotifications,
        icon: badgedIcon,
      );
    }
    return IconButton.filled(
      tooltip: tooltip,
      style: IconButton.styleFrom(
        backgroundColor: backgroundColor ?? AppColors.primary,
      ),
      onPressed: openNotifications,
      icon: badgedIcon,
    );
  }
}
