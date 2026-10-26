import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_formats.dart';
import '../../models/event_model.dart';
import '../shared/event_cover_image.dart';

const double _coverHeight = 176;

// what a pop-up tells about one event, under its title
class EventDetails extends StatelessWidget {
  const EventDetails({super.key, required this.event, this.children});

  final EventModel event;

  // instead of the club and the text
  final List<Widget>? children;

  @override
  Widget build(BuildContext context) {
    final day = eventDay(event);
    final quiet = context.text.body.copyWith(color: context.text.meta.color);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (event.coverUrl case final url?)
          Padding(
            padding: const EdgeInsets.only(
              top: NumerSpace.sm,
              bottom: NumerSpace.md,
            ),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(NumerRadius.tile),
              child: SizedBox(
                height: _coverHeight,
                child: EventCoverImage(url: url),
              ),
            ),
          ),
        FittedBox(
          fit: BoxFit.scaleDown,
          child: Text(
            timeRange(event.eventTime, event.eventEndTime),
            style: context.text.figure,
          ),
        ),
        Text(
          day == null ? event.eventDate : longDay(day),
          textAlign: TextAlign.center,
          style: context.text.heading.copyWith(fontWeight: FontWeight.w500),
        ),
        const SizedBox(height: NumerSpace.md),
        Text(event.location, textAlign: TextAlign.center, style: quiet),
        if (children case final children?)
          ...children
        else ...[
          Text(event.organizerName, textAlign: TextAlign.center, style: quiet),
          if (event.description.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: NumerSpace.lg),
              child: Text(
                event.description,
                textAlign: TextAlign.center,
                style: context.text.item.copyWith(fontWeight: FontWeight.w400),
              ),
            ),
        ],
      ],
    );
  }
}
