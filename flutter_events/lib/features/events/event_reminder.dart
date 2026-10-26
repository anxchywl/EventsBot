import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../core/event_reminders.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

bool canRemindOf(EventModel event) =>
    HostReminders.current != null &&
    event.isApproved &&
    (eventStartsAt(event)?.isAfter(DateTime.now()) ?? false);

// follows the reminder of one event, nothing is built while there can be none
class EventReminderBuilder extends StatefulWidget {
  const EventReminderBuilder({
    super.key,
    required this.event,
    required this.builder,
  });

  final EventModel event;
  final Widget Function(BuildContext context, bool isSet, VoidCallback toggle)
  builder;

  @override
  State<EventReminderBuilder> createState() => _EventReminderBuilderState();
}

class _EventReminderBuilderState extends State<EventReminderBuilder>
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

  // a reminder removed elsewhere, such as from the host's home, must not keep showing as set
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
    try {
      if (reminders.isSet(reminder.eventId)) {
        await reminders.clear(reminder.eventId);
      } else {
        await reminders.set(reminder);
        HapticFeedback.lightImpact();
      }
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
  Widget build(BuildContext context) => canRemindOf(widget.event)
      ? widget.builder(
          context,
          HostReminders.current!.isSet(widget.event.id),
          _toggle,
        )
      : const SizedBox.shrink();
}
