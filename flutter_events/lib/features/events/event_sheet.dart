import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/api_client.dart';
import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import 'event_actions.dart';
import 'event_details.dart';
import 'event_going.dart';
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
    unawaited(countOpened(widget.event.id));
  }

  Future<void> _refresh() async {
    try {
      await EventCache.instance.event(widget.event.id, force: true);
    } on ApiException {
      return;
    }
  }

  Future<void> _register(Uri url) async {
    unawaited(countRegister(widget.event.id));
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
      return EventGoingBuilder(
        event: event,
        builder: (context, going) => _content(context, event, going),
      );
    },
  );

  Widget _content(BuildContext context, EventModel event, EventGoing? going) {
    final url = _link(event);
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
          EventActions(
            going: going,
            onRegister: url == null ? null : () => unawaited(_register(url)),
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
