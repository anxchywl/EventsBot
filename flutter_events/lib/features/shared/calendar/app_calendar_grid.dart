import 'package:flutter/material.dart';
import 'package:numer_ui/compat.dart';

const double _cellHeight = 42;

class CalendarDayLoad {
  const CalendarDayLoad({required this.count, required this.allMuted});

  final int count;
  final bool allMuted;
}

class CalendarMonthSection extends StatelessWidget {
  const CalendarMonthSection({
    super.key,
    required this.month,
    required this.selected,
    required this.today,
    required this.dayLoads,
    required this.onSelect,
  });

  final DateTime month;
  final DateTime selected;
  final DateTime today;
  final Map<DateTime, CalendarDayLoad> dayLoads;
  final ValueChanged<DateTime> onSelect;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        NumerSpace.md,
        NumerSpace.xs,
        NumerSpace.md,
        NumerSpace.md,
      ),
      child: Column(
        children: [
          const _WeekdayRow(),
          const SizedBox(height: NumerSpace.sm),
          Expanded(
            child: ClipRect(
              child: _MonthGrid(
                month: month,
                selected: selected,
                today: today,
                dayLoads: dayLoads,
                onSelect: onSelect,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _WeekdayRow extends StatelessWidget {
  const _WeekdayRow();

  @override
  Widget build(BuildContext context) {
    final narrow = MaterialLocalizations.of(context).narrowWeekdays;
    // monday first, the iso week order, while narrow weekdays start on sunday
    final labels = [...narrow.skip(1), narrow.first];
    return Row(
      children: [
        for (final label in labels)
          Expanded(
            child: Center(child: Text(label, style: context.text.meta)),
          ),
      ],
    );
  }
}

class _MonthGrid extends StatelessWidget {
  const _MonthGrid({
    required this.month,
    required this.selected,
    required this.today,
    required this.dayLoads,
    required this.onSelect,
  });

  final DateTime month;
  final DateTime selected;
  final DateTime today;
  final Map<DateTime, CalendarDayLoad> dayLoads;
  final ValueChanged<DateTime> onSelect;

  @override
  Widget build(BuildContext context) {
    final startOffset = month.weekday - 1;
    final daysInMonth = DateTime(month.year, month.month + 1, 0).day;
    final totalRows = (startOffset + daysInMonth + 6) ~/ 7;

    final rows = <Widget>[];
    for (var row = 0; row < totalRows; row++) {
      final cells = <Widget>[];
      for (var col = 0; col < 7; col++) {
        final dayNum = row * 7 + col - startOffset + 1;
        if (dayNum < 1 || dayNum > daysInMonth) {
          cells.add(const Expanded(child: SizedBox(height: _cellHeight)));
          continue;
        }
        final date = DateTime(month.year, month.month, dayNum);
        cells.add(
          Expanded(
            child: GestureDetector(
              onTap: () => onSelect(date),
              behavior: HitTestBehavior.opaque,
              child: _DayCell(
                day: dayNum,
                isToday: date == today,
                isSelected: date == selected,
                isFuture: date.isAfter(today),
                load: dayLoads[date],
              ),
            ),
          ),
        );
      }
      rows.add(Expanded(child: Row(children: cells)));
      if (row < totalRows - 1) rows.add(const SizedBox(height: 2));
    }
    return Column(children: rows);
  }
}

class _DayCell extends StatelessWidget {
  const _DayCell({
    required this.day,
    required this.isToday,
    required this.isSelected,
    required this.isFuture,
    required this.load,
  });

  final int day;
  final bool isToday;
  final bool isSelected;
  final bool isFuture;
  final CalendarDayLoad? load;

  @override
  Widget build(BuildContext context) {
    final colors = AppColors.of(context);
    final accent = colors.primary;
    final muted = colors.textSecondary;
    final eventCount = load?.count ?? 0;
    final hasEvents = eventCount > 0;
    final allMuted = load?.allMuted ?? false;

    final Color background;
    if (isSelected) {
      background = accent;
    } else if (isToday) {
      background = accent.withValues(alpha: 0.12);
    } else if (allMuted) {
      background = muted.withValues(alpha: 0.12);
    } else if (eventCount >= 5) {
      background = accent.withValues(alpha: 0.65);
    } else if (eventCount >= 3) {
      background = accent.withValues(alpha: 0.38);
    } else if (hasEvents) {
      background = accent.withValues(alpha: 0.15);
    } else {
      background = colors.transparent;
    }

    final Color numberColor;
    if (isSelected || (eventCount >= 3 && !allMuted)) {
      numberColor = colors.white;
    } else if (!isFuture && !isToday) {
      numberColor = colors.textSecondary;
    } else {
      numberColor = colors.textPrimary;
    }

    return AnimatedContainer(
      duration: NumerMotion.of(context, NumerMotion.base),
      curve: NumerMotion.enter,
      height: _cellHeight,
      margin: const EdgeInsets.all(2.5),
      decoration: BoxDecoration(
        color: background,
        borderRadius: BorderRadius.circular(NumerRadius.md),
        border: isToday || (hasEvents && !isSelected)
            ? Border.all(
                color: isToday
                    ? accent.withValues(alpha: 0.50)
                    : (allMuted ? muted : accent).withValues(alpha: 0.22),
                width: isToday ? 1.5 : 1,
              )
            : null,
      ),
      alignment: Alignment.center,
      child: Text(
        '$day',
        style: context.text.body.copyWith(color: numberColor),
      ),
    );
  }
}
