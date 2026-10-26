import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../events/event_reminder.dart';
import 'event_feed.dart';

const double _timeWidth = 56;
const double _maxTextScale = 1.6;

// what a list shows while it has nothing, otherwise the list
class FeedSliver extends StatelessWidget {
  const FeedSliver({
    super.key,
    required this.feed,
    required this.emptyText,
    required this.children,
  });

  final EventFeed feed;
  final String emptyText;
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
      return const SliverToBoxAdapter(child: NumerSkeleton(rows: 6));
    }
    if (children.isEmpty) {
      return SliverFillRemaining(
        hasScrollBody: false,
        child: Center(child: Text(emptyText, style: context.text.heading)),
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
      child: Text(
        title,
        style: context.text.figureSmall.copyWith(fontSize: 19),
      ),
    ),
  );
}

class EventRow extends StatelessWidget {
  const EventRow({super.key, required this.event, required this.onTap});

  final EventModel event;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => MediaQuery.withClampedTextScaling(
    maxScaleFactor: _maxTextScale,
    child: Row(
      children: [
        Expanded(
          child: NumerPressable(
            style: NumerPressStyle.tile,
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: NumerSpace.sm + 1),
              child: Builder(builder: _content),
            ),
          ),
        ),
        ConstrainedBox(
          constraints: const BoxConstraints(minWidth: NumerSpace.lg),
          child: Padding(
            padding: const EdgeInsets.only(right: NumerSpace.xs),
            child: EventReminderBuilder(
              event: event,
              builder: (context, isSet, toggle) => NumerBell(
                isOn: isSet,
                label: EventsL10n.current.remindOf(event.title),
                onChanged: (_) => toggle(),
              ),
            ),
          ),
        ),
      ],
    ),
  );

  Widget _content(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    spacing: NumerSpace.lg,
    children: [
      SizedBox(
        width: MediaQuery.textScalerOf(context).scale(_timeWidth),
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

// a row with its date or status on the right
class EventLine extends StatelessWidget {
  const EventLine({
    super.key,
    required this.title,
    required this.detail,
    required this.trailing,
    required this.onTap,
  });

  final String title;
  final String detail;
  final Widget trailing;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => NumerPressable(
    style: NumerPressStyle.tile,
    onTap: onTap,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(
        0,
        NumerSpace.sm + 2,
        NumerSpace.lg,
        NumerSpace.sm + 2,
      ),
      child: Row(
        spacing: NumerSpace.lg,
        children: [
          Expanded(child: _lines(context, title, detail)),
          trailing,
        ],
      ),
    ),
  );
}
