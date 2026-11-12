import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../core/event_reminders.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

bool canKeep(EventModel event) =>
    HostReminders.current != null &&
    event.isApproved &&
    (eventStartsAt(event)?.isAfter(DateTime.now()) ?? false);

// what the host keeps about one event
class EventFavorite {
  const EventFavorite({required this.isKept, required this.toggle});

  final bool isKept;
  final Future<void> Function() toggle;
}

// follows the favorite of one event, also when it changes elsewhere
class EventFavoriteBuilder extends StatefulWidget {
  const EventFavoriteBuilder({
    super.key,
    required this.event,
    required this.builder,
  });

  final EventModel event;

  // gets null while the event cannot be kept
  final Widget Function(BuildContext context, EventFavorite? favorite) builder;

  @override
  State<EventFavoriteBuilder> createState() => _EventFavoriteBuilderState();
}

class _EventFavoriteBuilderState extends State<EventFavoriteBuilder>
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
    HapticFeedback.lightImpact();
    try {
      reminders.isSet(reminder.eventId)
          ? await reminders.clear(reminder.eventId)
          : await reminders.set(reminder);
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
      reminders == null || !canKeep(widget.event)
          ? null
          : EventFavorite(isKept: reminders.isSet(id), toggle: _toggle),
    );
  }
}
