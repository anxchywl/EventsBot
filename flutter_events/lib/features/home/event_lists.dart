import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../shared/event_cover_image.dart';
import 'event_feed.dart';

const double eventTimeWidth = 56;
const double eventCoverSide = 72;
const double eventRowMaxTextScale = 1.6;
const double eventRowInset = NumerSpace.sm + 1;
const double eventLineInset = NumerSpace.sm + 2;

TextStyle dayTitleStyle(BuildContext context) =>
    context.text.figureSmall.copyWith(fontSize: 19);

// what a list shows while it has nothing, otherwise the list
class FeedSliver extends StatelessWidget {
  const FeedSliver({
    super.key,
    required this.feed,
    required this.emptyText,
    required this.skeleton,
    required this.children,
  });

  final EventFeed feed;
  final String emptyText;
  final Widget skeleton;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    if (feed.error case final error?) {
      return SliverToBoxAdapter(
        child: NumerErrorState(
          message: error,
          retryLabel: strings.retry,
          onRetry: () => feed.refresh(force: true),
        ),
      );
    }
    if (feed.items == null) {
      return SliverToBoxAdapter(child: skeleton);
    }
    if (children.isEmpty) {
      return SliverFillRemaining(
        hasScrollBody: false,
        child: Center(
          child: NumerPending(
            child: Text(emptyText, style: context.text.heading),
          ),
        ),
      );
    }
    return SliverPadding(
      padding: EdgeInsets.fromLTRB(
        NumerSpace.lg,
        0,
        0,
        NumerSpace.xxxl + MediaQuery.paddingOf(context).bottom,
      ),
      sliver: SliverList.list(
        children: [
          if (feed.isStale)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                0,
                NumerSpace.sm,
                NumerSpace.lg,
                0,
              ),
              child: Text(
                strings.offlineShowingCached,
                textAlign: TextAlign.center,
                style: context.text.label,
              ),
            ),
          ...children,
        ],
      ),
    );
  }
}

List<EventModel> eventsByStart(Iterable<EventModel> events) =>
    [...events]..sort((a, b) {
      final first = eventStartsAt(a);
      final second = eventStartsAt(b);
      if (first == null || second == null) return a.id.compareTo(b.id);
      final order = first.compareTo(second);
      return order == 0 ? a.id.compareTo(b.id) : order;
    });

// the nearest first, under the name of their day
List<Widget> dayGroups(
  BuildContext context, {
  required List<EventModel> events,
  required DateTime today,
  required ValueChanged<EventModel> onOpen,
}) {
  final children = <Widget>[];
  DateTime? shown;
  for (final event in events) {
    final day = eventDay(event);
    if (day != null && day != shown) {
      children.add(_DayTitle(dayTitle(day, today)));
      shown = day;
    }
    children.add(
      EventRow(
        key: ValueKey(event.id),
        event: event,
        onTap: () => onOpen(event),
      ),
    );
  }
  return children;
}

// the latest first, with their date instead of a day above them
List<Widget> pastLines(
  Iterable<EventModel> events, {
  required DateTime today,
  required ValueChanged<EventModel> onOpen,
}) => [
  for (final event in eventsByStart(events.where(isEventOver)).reversed)
    EventLine(
      key: ValueKey(event.id),
      title: event.title,
      detail: eventDate(event, today),
      trailing: switch (event.coverUrl) {
        null => null,
        final url => EventThumbnail(url: url),
      },
      onTap: () => onOpen(event),
    ),
];

// the same under one title, nothing when there are none
List<Widget> pastGroup(
  Iterable<EventModel> events, {
  required DateTime today,
  required ValueChanged<EventModel> onOpen,
}) {
  final lines = pastLines(events, today: today, onOpen: onOpen);
  return lines.isEmpty
      ? const []
      : [_DayTitle(EventsL10n.current.past), ...lines];
}

String eventDate(EventModel event, DateTime today) => switch (eventDay(event)) {
  null => event.eventDate,
  final day => shortDay(day, today),
};

class _DayTitle extends StatelessWidget {
  const _DayTitle(this.title);

  final String title;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(
      0,
      NumerSpace.xl,
      NumerSpace.lg,
      NumerSpace.xs,
    ),
    child: Semantics(
      header: true,
      child: Text(title, style: dayTitleStyle(context)),
    ),
  );
}

class EventRow extends StatelessWidget {
  const EventRow({super.key, required this.event, required this.onTap});

  final EventModel event;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => MediaQuery.withClampedTextScaling(
    maxScaleFactor: eventRowMaxTextScale,
    child: NumerPressable(
      style: NumerPressStyle.tile,
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          0,
          eventRowInset,
          NumerSpace.lg,
          eventRowInset,
        ),
        child: Row(
          spacing: NumerSpace.lg,
          children: [
            Expanded(child: Builder(builder: _content)),
            if (event.coverUrl case final url?) EventThumbnail(url: url),
          ],
        ),
      ),
    ),
  );

  Widget _content(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    spacing: NumerSpace.lg,
    children: [
      SizedBox(
        width: MediaQuery.textScalerOf(context).scale(eventTimeWidth),
        child: _lines(
          context,
          isOneLine: true,
          clockTime(event.eventTime),
          switch (event.eventEndTime) {
            null => null,
            final end => clockTime(end),
          },
        ),
      ),
      Expanded(child: _lines(context, event.title, event.location)),
    ],
  );
}

Widget _lines(
  BuildContext context,
  String first,
  String? second, {
  bool isOneLine = false,
}) => Column(
  crossAxisAlignment: CrossAxisAlignment.start,
  children: [
    Text(first, softWrap: !isOneLine, style: context.text.heading),
    if (second != null)
      Text(second, softWrap: !isOneLine, style: context.text.label),
  ],
);

class EventThumbnail extends StatelessWidget {
  const EventThumbnail({super.key, required this.url});

  final String url;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: ClipRRect(
      borderRadius: BorderRadius.circular(NumerRadius.lg),
      child: SizedBox.square(
        dimension: eventCoverSide,
        child: EventCoverImage(url: url, side: eventCoverSide),
      ),
    ),
  );
}

// a row with its status or picture on the right
class EventLine extends StatelessWidget {
  const EventLine({
    super.key,
    required this.title,
    required this.detail,
    this.trailing,
    required this.onTap,
  });

  final String title;
  final String detail;
  final Widget? trailing;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => NumerPressable(
    style: NumerPressStyle.tile,
    onTap: onTap,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(
        0,
        eventLineInset,
        NumerSpace.lg,
        eventLineInset,
      ),
      child: Row(
        spacing: NumerSpace.lg,
        children: [
          Expanded(child: _lines(context, title, detail)),
          ?trailing,
        ],
      ),
    ),
  );
}
