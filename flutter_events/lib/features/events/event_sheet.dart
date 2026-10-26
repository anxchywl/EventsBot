import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import 'event_details.dart';
import 'event_reminder.dart';
import 'moderation_screen.dart';

Future<void> showEventSheet(
  BuildContext context,
  EventModel event, {
  Future<bool> Function(Uri)? openLink,
}) => showNumerFormSheet<void>(
  context,
  builder: (_) => EventsStringsScope(
    child: EventSheet(event: event, openLink: openLink),
  ),
);

class EventSheet extends StatefulWidget {
  const EventSheet({super.key, required this.event, this.openLink});

  final EventModel event;

  // without one the address is copied
  final Future<bool> Function(Uri)? openLink;

  @override
  State<EventSheet> createState() => _EventSheetState();
}

class _EventSheetState extends State<EventSheet> {
  @override
  void initState() {
    super.initState();
    EventCache.instance.seed(widget.event);
    unawaited(_refresh());
  }

  // the server also counts the view
  Future<void> _refresh() async {
    try {
      await EventCache.instance.event(widget.event.id, force: true);
    } on ApiException {
      return;
    }
  }

  Future<void> _register(Uri url) async {
    final openLink = widget.openLink;
    if (openLink == null) {
      await Clipboard.setData(ClipboardData(text: '$url'));
      return;
    }
    await openLink(url);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: EventCache.instance,
    builder: (context, _) {
      final event =
          EventCache.instance.peekEvent(widget.event.id) ?? widget.event;
      return NumerSheetFrame(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            NumerSheetBar(
              title: event.title,
              hasBack: false,
              actions: [
                if (AuthStore.isAdmin)
                  NumerSheetBarAction(
                    icon: Icons.fact_check_outlined,
                    tooltip: EventsL10n.current.reviewEvent,
                    onPressed: () => openModeration(context, event),
                  ),
              ],
            ),
            const SizedBox(height: NumerSpace.sm),
            EventDetails(event: event),
            _buttons(event),
          ],
        ),
      );
    },
  );

  Widget _buttons(EventModel event) {
    final strings = EventsL10n.current;
    final url = _link(event);
    final canRemind = canRemindOf(event);
    if (!canRemind && url == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: NumerSpace.xl),
      child: Row(
        spacing: NumerSpace.sm,
        children: [
          if (canRemind)
            Expanded(
              child: EventReminderBuilder(
                event: event,
                builder: (context, isSet, toggle) => FilledButton(
                  onPressed: toggle,
                  child: Text(isSet ? strings.reminderSet : strings.remindMe),
                ),
              ),
            ),
          if (url != null)
            Expanded(
              child: FilledButton(
                onPressed: () => unawaited(_register(url)),
                child: Text(strings.register),
              ),
            ),
        ],
      ),
    );
  }

  Uri? _link(EventModel event) {
    final url = Uri.tryParse(event.registrationUrl ?? '');
    return url != null && (url.isScheme('https') || url.isScheme('http'))
        ? url
        : null;
  }
}
