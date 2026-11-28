import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';

// release builds must pass the https endpoint so a token never goes to a cleartext lan address
const String _kApiBaseUrlOverride = String.fromEnvironment('API_BASE_URL');

abstract final class EventsApi {
  // the host passes it to EventsFeature, the standalone app resolves it in main
  static String baseUrl = '';

  static String resolveStandalone() {
    if (_kApiBaseUrlOverride.isNotEmpty) {
      return _kApiBaseUrlOverride;
    }
    if (kReleaseMode) {
      throw StateError(
        'API_BASE_URL is not set. Release builds must pass '
        '--dart-define=API_BASE_URL=https://your-production-host',
      );
    }
    // the local dev backend runs on 8001 because 8000 is taken by another app
    const localPort = 8001;
    // android emulators reach the host machine through 10.0.2.2
    if (!kIsWeb && Platform.isAndroid) return 'http://10.0.2.2:$localPort';
    return 'http://127.0.0.1:$localPort';
  }
}
