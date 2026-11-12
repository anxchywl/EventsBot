import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_formats.dart';
import '../../models/event_model.dart';
import '../shared/event_cover_image.dart';

const double _coverHeight = 176;
const double _dateWidth = 52;

// what a pop-up tells about one event, under its title
class EventDetails extends StatelessWidget {
  const EventDetails({super.key, required this.event, this.children});

  final EventModel event;

  // instead of the club and the text
  final List<Widget>? children;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (event.coverUrl case final url?)
        Padding(
          padding: const EdgeInsets.only(top: NumerSpace.sm),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(NumerRadius.tile),
            child: SizedBox(
              height: _coverHeight,
              child: EventCoverImage(url: url),
            ),
          ),
        ),
      const SizedBox(height: NumerSpace.lg),
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: NumerSpace.md,
        children: [
          if (eventDay(event) case final day?) _date(context, day),
          Expanded(child: _facts(context)),
        ],
      ),
    ],
  );

  Widget _date(BuildContext context, DateTime day) => ConstrainedBox(
    constraints: const BoxConstraints(minWidth: _dateWidth),
    child: Semantics(
      label: longDay(day),
      excludeSemantics: true,
      child: Column(
        children: [
          Text(
            monthName(day),
            style: context.text.label.copyWith(
              color: Theme.of(context).colorScheme.primary,
            ),
          ),
          Text('${day.day}', style: context.text.figure),
        ],
      ),
    ),
  );

  Widget _facts(BuildContext context) {
    final hours = timeRange(event.eventTime, event.eventEndTime);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(switch (eventDay(event)) {
          null => '${event.eventDate}, $hours',
          final day => '${weekdayName(day)}, $hours',
        }, style: context.text.heading),
        Text(event.location, style: context.text.label),
        if (children case final children?)
          ...children
        else ...[
          Text(event.organizerName, style: context.text.label),
          if (event.description.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: NumerSpace.md),
              child: Text(
                event.description,
                style: context.text.item.copyWith(fontWeight: FontWeight.w400),
              ),
            ),
        ],
      ],
    );
  }
}
