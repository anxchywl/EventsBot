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
  EventGoing Function()? sampleGoing,
}) => showNumerFormSheet<void>(
  context,
  builder: (_) => EventsStringsScope(
    child: EventSheet(
      event: event,
      openLink: openLink,
      sampleGoing: sampleGoing,
    ),
  ),
);

class EventSheet extends StatefulWidget {
  const EventSheet({
    super.key,
    required this.event,
    this.openLink,
    this.sampleGoing,
  });

  final EventModel event;
  final EventGoing Function()? sampleGoing;

  // without one the address is copied
  final Future<bool> Function(Uri)? openLink;

  @override
  State<EventSheet> createState() => _EventSheetState();
}

class _EventSheetState extends State<EventSheet> {
  @override
  void initState() {
    super.initState();
    if (widget.sampleGoing != null) return;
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
  Widget build(BuildContext context) {
    if (widget.sampleGoing case final readGoing?) {
      final going = readGoing();
      return _content(
        widget.event,
        EventGoing(
          isGoing: going.isGoing,
          toggle: () async {
            NumerFeedback.play(NumerTouch.done);
            await going.toggle();
            if (mounted) setState(() {});
          },
        ),
      );
    }
    return ListenableBuilder(
      listenable: EventCache.instance,
      builder: (context, _) {
        final event =
            EventCache.instance.peekEvent(widget.event.id) ?? widget.event;
        final url = _link(event);
        return EventGoingBuilder(
          event: event,
          builder: (context, going) => _content(
            event,
            going,
            onReview: AuthStore.isAdmin
                ? () => openModeration(context, event)
                : null,
            onRegister: url == null ? null : () => unawaited(_register(url)),
          ),
        );
      },
    );
  }

  Widget _content(
    EventModel event,
    EventGoing? going, {
    VoidCallback? onReview,
    VoidCallback? onRegister,
  }) => NumerSheetFrame(
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        NumerSheetBar(
          title: event.title,
          hasBack: false,
          actions: [
            if (onReview != null)
              NumerSheetBarAction(
                icon: Icons.fact_check_outlined,
                tooltip: EventsL10n.current.reviewEvent,
                onPressed: onReview,
              ),
          ],
        ),
        const SizedBox(height: NumerSpace.sm),
        EventDetails(event: event),
        EventActions(going: going, onRegister: onRegister),
      ],
    ),
  );

  Uri? _link(EventModel event) {
    final url = Uri.tryParse(event.registrationUrl ?? '');
    return url != null && (url.isScheme('https') || url.isScheme('http'))
        ? url
        : null;
  }
}
