import 'package:flutter/material.dart';
import 'package:numer_ui/compat.dart';

import '../../../l10n/events_strings.dart';
import 'app_calendar_event.dart';

const double _rowHeight = 76;
const double _timeWidth = 48;
const double _railWidth = 28;
const double _dotSize = 11;

typedef _TimelineItem = ({
  AppCalendarEvent event,
  bool showTime,
  bool overlaps,
});

class CalendarEventList extends StatelessWidget {
  const CalendarEventList({
    super.key,
    required this.dateLabel,
    required this.events,
    this.emptyStateTitle,
    this.onEventTap,
  });

  final String dateLabel;
  final List<AppCalendarEvent> events;
  final String? emptyStateTitle;
  final ValueChanged<AppCalendarEvent>? onEventTap;

  @override
  Widget build(BuildContext context) {
    final colors = AppColors.of(context);
    final items = _timelineItems();
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        NumerSpace.xs,
        NumerSpace.lg,
        NumerSpace.xs,
        NumerSpace.xl,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: NumerSpace.md),
            child: Text(
              dateLabel,
              textAlign: TextAlign.center,
              style: context.text.sectionTitle,
            ),
          ),
          const SizedBox(height: NumerSpace.md),
          Container(
            decoration: BoxDecoration(
              color: colors.surface,
              borderRadius: BorderRadius.circular(NumerRadius.lg),
            ),
            clipBehavior: Clip.antiAlias,
            child: items.isEmpty
                ? Padding(
                    padding: const EdgeInsets.symmetric(
                      vertical: NumerSpace.xl,
                      horizontal: NumerSpace.lg,
                    ),
                    child: Text(
                      emptyStateTitle ?? EventsL10n.current.available,
                      textAlign: TextAlign.center,
                      style: context.text.body.copyWith(
                        color: colors.textSecondary,
                      ),
                    ),
                  )
                : Column(
                    children: [
                      for (var index = 0; index < items.length; index++)
                        _EventRow(
                          item: items[index],
                          isFirst: index == 0,
                          isLast: index == items.length - 1,
                          onTap: onEventTap,
                        ),
                    ],
                  ),
          ),
        ],
      ),
    );
  }

  List<_TimelineItem> _timelineItems() {
    final result = <_TimelineItem>[];
    int? previousStart;
    int? activeEnd;

    for (final event in events) {
      final time = event.time;
      final start = time == null ? null : time.hour * 60 + time.minute;
      final endTime = event.endTime;
      final end = endTime == null ? start : endTime.hour * 60 + endTime.minute;
      final sameStart = start != null && start == previousStart;
      final overlaps =
          start != null &&
          activeEnd != null &&
          (sameStart || start < activeEnd);

      result.add((event: event, showTime: !sameStart, overlaps: overlaps));

      if (start != null) {
        previousStart = start;
        final effectiveEnd = end ?? start;
        if (activeEnd == null || effectiveEnd > activeEnd) {
          activeEnd = effectiveEnd;
        }
      }
    }
    return result;
  }
}

class _EventRow extends StatelessWidget {
  const _EventRow({
    required this.item,
    required this.isFirst,
    required this.isLast,
    required this.onTap,
  });

  final _TimelineItem item;
  final bool isFirst;
  final bool isLast;
  final ValueChanged<AppCalendarEvent>? onTap;

  static String? _format(TimeOfDay? time) {
    if (time == null) return null;
    return '${time.hour.toString().padLeft(2, '0')}:'
        '${time.minute.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final event = item.event;
    final onTap = this.onTap;
    return InkWell(
      onTap: onTap == null ? null : () => onTap(event),
      child: SizedBox(
        height: _rowHeight,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.only(left: NumerSpace.md),
              child: SizedBox(width: _timeWidth, child: _times(context)),
            ),
            SizedBox(width: _railWidth, child: _rail(context)),
            Expanded(child: _details(context)),
          ],
        ),
      ),
    );
  }

  Widget _times(BuildContext context) {
    final end = _format(item.event.endTime);
    return Column(
      mainAxisAlignment: MainAxisAlignment.center,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (item.showTime) ...[
          Text(_format(item.event.time) ?? '--:--', style: context.text.body),
          if (end != null) Text(end, style: context.text.meta),
        ],
      ],
    );
  }

  Widget _rail(BuildContext context) {
    final colors = AppColors.of(context);
    final color = item.event.muted ? colors.textSecondary : colors.primary;
    final line = color.withValues(alpha: 0.24);
    return Column(
      children: [
        Expanded(
          child: Container(
            width: 2,
            color: isFirst ? colors.transparent : line,
          ),
        ),
        SizedBox(
          width: 22,
          height: 13,
          child: Stack(
            alignment: Alignment.center,
            children: [
              if (item.overlaps)
                Align(
                  alignment: Alignment.centerRight,
                  child: Container(
                    width: 14,
                    height: 2,
                    color: color.withValues(alpha: 0.28),
                  ),
                ),
              Align(
                alignment: item.overlaps
                    ? Alignment.centerRight
                    : Alignment.center,
                child: Container(
                  width: _dotSize,
                  height: _dotSize,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                    border: Border.all(color: colors.surface, width: 2),
                  ),
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: Container(width: 2, color: isLast ? colors.transparent : line),
        ),
      ],
    );
  }

  Widget _details(BuildContext context) {
    final subtitle = item.event.subtitle;
    return Container(
      padding: const EdgeInsets.only(right: NumerSpace.md),
      decoration: BoxDecoration(
        border: isLast
            ? null
            : Border(bottom: BorderSide(color: AppColors.of(context).divider)),
      ),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            item.event.title,
            style: context.text.rowTitle,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          if (subtitle != null)
            Text(
              subtitle,
              style: context.text.meta,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
        ],
      ),
    );
  }
}
