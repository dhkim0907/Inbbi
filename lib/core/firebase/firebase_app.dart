import 'package:firebase_core/firebase_core.dart';

Future<FirebaseApp>? _initializing;

/// Auth and messaging share the default Firebase app.
Future<FirebaseApp> initializeInbbiFirebase(FirebaseOptions options) =>
    _initializing ??= _initialize(options);

Future<FirebaseApp> _initialize(FirebaseOptions options) async {
  try {
    return await Firebase.initializeApp(options: options);
  } catch (_) {
    _initializing = null;
    rethrow;
  }
}
