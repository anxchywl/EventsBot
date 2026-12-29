import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';

const _period = Duration(seconds: 20);

// asks for changes on a timer, only while the page is in front of someone
mixin Watching<T extends StatefulWidget> on State<T> {
  AppLifecycleListener? _lifecycle;
  ValueListenable<bool>? _mode;
  Timer? _timer;
  bool _isAwake = true;

  // the app itself is in front
  bool get isAwake => _isAwake;

  bool get isWatching => _isAwake && (_mode?.value ?? true);

  bool get watchesChanges => true;

  // live changes cover the time between two of these
  void onWatch();

  // the page left the front or came back to it
  void onWatchingChanged(bool isWatching) {}

  @override
  void initState() {
    super.initState();
    if (!watchesChanges) return;
    _lifecycle = AppLifecycleListener(
      onHide: () => _wake(false),
      onShow: () => _wake(true),
    );
    _timer = Timer.periodic(_period, (_) => onWatch());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!watchesChanges) return;
    final mode = TickerMode.getNotifier(context);
    if (identical(mode, _mode)) return;
    _mode?.removeListener(_update);
    _mode = mode..addListener(_update);
    if (isWatching != (_timer != null)) scheduleMicrotask(_update);
  }

  @override
  void dispose() {
    _mode?.removeListener(_update);
    _lifecycle?.dispose();
    _timer?.cancel();
    super.dispose();
  }

  void _wake(bool isAwake) {
    _isAwake = isAwake;
    _update();
  }

  void _update() {
    if (!mounted || isWatching == (_timer != null)) return;
    _timer?.cancel();
    _timer = isWatching ? Timer.periodic(_period, (_) => onWatch()) : null;
    if (isWatching) onWatch();
    onWatchingChanged(isWatching);
  }
}
