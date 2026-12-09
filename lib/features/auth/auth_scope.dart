import 'package:flutter/widgets.dart';

import 'auth_session_service.dart';

class AuthScope extends InheritedWidget {
  const AuthScope({super.key, required this.service, required super.child});

  final AuthSessionService service;

  static AuthSessionService? maybeOf(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AuthScope>()?.service;

  static AuthSessionService of(BuildContext context) {
    final service = maybeOf(context);
    assert(service != null, 'AuthScope is missing');
    return service!;
  }

  @override
  bool updateShouldNotify(AuthScope oldWidget) => service != oldWidget.service;
}
