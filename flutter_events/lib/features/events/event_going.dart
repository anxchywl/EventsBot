import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../core/event_reminders.dart';
import '../../core/going_sync.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

bool canGo(EventModel event) =>
    HostReminders.current != null &&
    event.isApproved &&
    (eventStartsAt(event)?.isAfter(DateTime.now()) ?? false);

// whether the person goes, the host keeps the answer
class EventGoing {
  const EventGoing({required this.isGoing, required this.toggle});

  final bool isGoing;
  final Future<void> Function() toggle;
}

// follows the answer about one event, also when it changes elsewhere
class EventGoingBuilder extends StatefulWidget {
  const EventGoingBuilder({
    super.key,
    required this.event,
    required this.builder,
  });

  final EventModel event;

  // gets null once the event has started
  final Widget Function(BuildContext context, EventGoing? going) builder;

  @override
  State<EventGoingBuilder> createState() => _EventGoingBuilderState();
}

class _EventGoingBuilderState extends State<EventGoingBuilder>
    with WidgetsBindingObserver {
  bool _isBusy = false;
  Listenable? _listening;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    HostReminders.changes.addListener(_onHostChanged);
    _listen();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    HostReminders.changes.removeListener(_onHostChanged);
    _listening?.removeListener(_reread);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _reread();
  }

  void _onHostChanged() {
    _listen();
    _reread();
  }

  void _listen() {
    _listening?.removeListener(_reread);
    final reminders = HostReminders.current;
    _listening = reminders is Listenable ? reminders as Listenable : null;
    _listening?.addListener(_reread);
  }

  void _reread() {
    if (mounted) setState(() {});
  }

  Future<void> _toggle() async {
    final reminders = HostReminders.current;
    final reminder = eventReminderOf(widget.event);
    if (reminders == null || reminder == null || _isBusy) return;
    _isBusy = true;
    NumerFeedback.play(NumerTouch.done);
    try {
      final wasGoing = reminders.isSet(reminder.eventId);
      wasGoing
          ? await reminders.clear(reminder.eventId)
          : await reminders.set(reminder);
      GoingSync.instance.answered(reminder.eventId, isGoing: !wasGoing);
    } on Exception {
      if (mounted) {
        showNumerMessage(
          context,
          EventsL10n.current.reminderFailed,
          isError: true,
        );
      }
    } finally {
      _isBusy = false;
      _reread();
    }
  }

  @override
  Widget build(BuildContext context) {
    final reminders = HostReminders.current;
    final id = widget.event.id;
    return widget.builder(
      context,
      reminders == null || !canGo(widget.event)
          ? null
          : EventGoing(isGoing: reminders.isSet(id), toggle: _toggle),
    );
  }
}
