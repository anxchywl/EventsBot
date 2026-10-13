import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/compat.dart';

import '../../core/event_reminders.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../shared/app_feedback.dart';

class EventReminderButton extends StatefulWidget {
  const EventReminderButton({super.key, required this.event});

  final EventModel event;

  @override
  State<EventReminderButton> createState() => _EventReminderButtonState();
}

class _EventReminderButtonState extends State<EventReminderButton>
    with WidgetsBindingObserver {
  bool _busy = false;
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

  Future<void> _toggle(
    EventsReminders reminders,
    EventReminder reminder,
  ) async {
    final wasSet = reminders.isSet(reminder.eventId);
    setState(() => _busy = true);
    try {
      if (wasSet) {
        await reminders.clear(reminder.eventId);
      } else {
        await reminders.set(reminder);
        HapticFeedback.lightImpact();
      }
    } on Exception {
      if (mounted) {
        showEventFeedback(context, EventsL10n.current.reminderFailed);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final reminders = HostReminders.current;
    final reminder = eventReminderOf(widget.event);
    if (reminders == null ||
        reminder == null ||
        !widget.event.isApproved ||
        !reminder.startsAt.isAfter(DateTime.now())) {
      return const SizedBox.shrink();
    }
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: AppTextButton(
        text: reminders.isSet(reminder.eventId)
            ? EventsL10n.current.reminderSet
            : EventsL10n.current.remindMe,
        isLoading: _busy,
        loadingHint: EventsL10n.current.loading,
        onPressed: _busy ? null : () => _toggle(reminders, reminder),
      ),
    );
  }
}
