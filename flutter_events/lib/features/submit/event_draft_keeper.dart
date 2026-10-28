import 'dart:async';

import 'package:flutter/widgets.dart';

import '../../core/auth_store.dart';
import '../../core/event_draft_store.dart';
import 'event_form.dart';

const _pause = Duration(milliseconds: 400);

// a form closed half way is there again when it is opened, without a question
class EventDraftKeeper with WidgetsBindingObserver {
  EventDraftKeeper(this._form) {
    WidgetsBinding.instance.addObserver(this);
    _form.addListener(_wait);
  }

  final EventForm _form;
  final int? _userId = AuthStore.userId;
  Timer? _timer;
  bool _isDone = false;
  bool _isOpening = true;
  Future<void> _writing = Future.value();

  // true when there was one
  Future<bool> restore() async {
    final userId = _userId;
    if (userId == null) return _isOpening = false;
    final eventId = _form.editing?.id;
    final draft = await EventDraftStore.load(userId, eventId: eventId);
    _isOpening = false;
    // typed into before it was read, or closed again
    if (_isDone || draft == null || _form.isChanged) return false;
    if (_form.restore(draft)) return true;
    await EventDraftStore.clear(userId, eventId: eventId);
    return false;
  }

  void _wait() {
    if (_isDone || _isOpening) return;
    _timer?.cancel();
    _timer = Timer(_pause, save);
  }

  void save() {
    _timer?.cancel();
    final userId = _userId;
    if (_isDone || _isOpening || userId == null) return;
    final draft = _form.draftFor(userId);
    _write(
      () => draft == null
          ? EventDraftStore.clear(userId, eventId: _form.editing?.id)
          : EventDraftStore.save(draft),
    );
  }

  // one after another, so an older state never wins
  void _write(Future<void> Function() write) =>
      _writing = _writing.then((_) => write());

  // it was sent, nothing is left to keep
  void finish() {
    _timer?.cancel();
    _isDone = true;
    if (_userId case final userId?) {
      _write(() => EventDraftStore.clear(userId, eventId: _form.editing?.id));
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) save();
  }

  // before the form goes, its texts are read here for the last time
  void dispose() {
    save();
    _isDone = true;
    _form.removeListener(_wait);
    WidgetsBinding.instance.removeObserver(this);
  }
}
