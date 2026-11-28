import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/compat.dart';

import '../../../l10n/events_strings.dart';
import 'app_calendar_event.dart';
import 'app_calendar_event_list.dart';
import 'app_calendar_grid.dart';

export 'app_calendar_event.dart';

class AppCalendar extends StatefulWidget {
  const AppCalendar({
    super.key,
    this.events = const [],
    this.initialDate,
    this.showEventList = true,
    this.showTodayButton = false,
    this.todayLabel,
    this.todayButtonLabel,
    this.emptyStateTitle,
    this.onDateSelected,
    this.onEventTap,
  });

  final List<AppCalendarEvent> events;
  final DateTime? initialDate;
  final bool showEventList;
  final bool showTodayButton;
  final String? todayLabel;
  final String? todayButtonLabel;
  final String? emptyStateTitle;
  final ValueChanged<DateTime>? onDateSelected;
  final ValueChanged<AppCalendarEvent>? onEventTap;

  @override
  State<AppCalendar> createState() => _AppCalendarState();
}

class _AppCalendarState extends State<AppCalendar> {
  static const _monthRange = 12;
  static const _monthSectionExtent = 400.0;

  late DateTime _month;
  late DateTime _selected;
  late final PageController _pageController;

  static DateTime _dateOnly(DateTime dt) => DateTime(dt.year, dt.month, dt.day);

  int _pageIndexFor(DateTime month) {
    final today = DateTime.now();
    final offset = (month.year - today.year) * 12 + (month.month - today.month);
    final index = _monthRange + offset;
    return index.clamp(0, _monthRange * 2);
  }

  void _syncPageController(DateTime month) {
    final targetPage = _pageIndexFor(month);
    if (_pageController.hasClients &&
        _pageController.page?.round() != targetPage) {
      _pageController.animateToPage(
        targetPage,
        duration: NumerMotion.of(context, NumerMotion.slow),
        curve: NumerMotion.enter,
      );
    }
  }

  @override
  void initState() {
    super.initState();
    final initial = _dateOnly(widget.initialDate ?? DateTime.now());
    _selected = initial;
    _month = DateTime(initial.year, initial.month, 1);
    _pageController = PageController(initialPage: _pageIndexFor(_month));
  }

  @override
  void dispose() {
    _pageController.dispose();
    super.dispose();
  }

  void _selectDate(DateTime date) {
    HapticFeedback.selectionClick();
    final newMonth = DateTime(date.year, date.month, 1);
    setState(() {
      _selected = date;
      _month = newMonth;
    });
    _syncPageController(newMonth);
    widget.onDateSelected?.call(date);
  }

  void _goToToday() {
    HapticFeedback.selectionClick();
    final today = _dateOnly(DateTime.now());
    final todayMonth = DateTime(today.year, today.month, 1);
    setState(() {
      _month = todayMonth;
      _selected = today;
    });
    _syncPageController(todayMonth);
    widget.onDateSelected?.call(today);
  }

  Map<DateTime, CalendarDayLoad> _buildDayLoads() {
    final map = <DateTime, CalendarDayLoad>{};
    for (final event in widget.events) {
      final date = _dateOnly(event.date);
      final load = map[date];
      map[date] = CalendarDayLoad(
        count: (load?.count ?? 0) + 1,
        allMuted: (load?.allMuted ?? true) && event.muted,
      );
    }
    return map;
  }

  List<AppCalendarEvent> _eventsOn(DateTime date) {
    final list = widget.events.where((e) => _dateOnly(e.date) == date).toList();
    list.sort((a, b) {
      final ta = a.time;
      final tb = b.time;
      if (ta == null && tb == null) return a.title.compareTo(b.title);
      if (ta == null) return 1;
      if (tb == null) return -1;
      final startComparison = (ta.hour * 60 + ta.minute).compareTo(
        tb.hour * 60 + tb.minute,
      );
      if (startComparison != 0) return startComparison;

      final aEnd = a.endTime;
      final bEnd = b.endTime;
      final endComparison = (aEnd == null ? -1 : aEnd.hour * 60 + aEnd.minute)
          .compareTo(bEnd == null ? -1 : bEnd.hour * 60 + bEnd.minute);
      if (endComparison != 0) return endComparison;
      return a.title.compareTo(b.title);
    });
    return list;
  }

  @override
  Widget build(BuildContext context) {
    final colors = AppColors.of(context);
    final mloc = MaterialLocalizations.of(context);
    final today = _dateOnly(DateTime.now());
    final dayLoads = _buildDayLoads();
    final selectedDateLabel = _selected == today && widget.todayLabel != null
        ? widget.todayLabel!
        : mloc.formatMediumDate(_selected);

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          height: _monthSectionExtent,
          decoration: BoxDecoration(
            color: colors.surface,
            borderRadius: BorderRadius.circular(NumerRadius.xl),
          ),
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  NumerSpace.lg,
                  NumerSpace.lg,
                  NumerSpace.md,
                  NumerSpace.sm,
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        mloc.formatMonthYear(_month),
                        style: context.text.sectionTitle,
                      ),
                    ),
                    if (widget.showTodayButton)
                      TextButton(
                        onPressed: _goToToday,
                        child: Text(
                          widget.todayButtonLabel ?? EventsL10n.current.today,
                        ),
                      ),
                  ],
                ),
              ),
              Expanded(
                child: PageView.builder(
                  scrollDirection: Axis.vertical,
                  controller: _pageController,
                  onPageChanged: (pageIndex) {
                    final offset = pageIndex - _monthRange;
                    setState(
                      () => _month = DateTime(
                        today.year,
                        today.month + offset,
                        1,
                      ),
                    );
                  },
                  itemCount: _monthRange * 2 + 1,
                  itemBuilder: (context, index) {
                    final offset = index - _monthRange;
                    return CalendarMonthSection(
                      month: DateTime(today.year, today.month + offset, 1),
                      selected: _selected,
                      today: today,
                      dayLoads: dayLoads,
                      onSelect: _selectDate,
                    );
                  },
                ),
              ),
            ],
          ),
        ),
        if (widget.showEventList)
          CalendarEventList(
            dateLabel: selectedDateLabel,
            events: _eventsOn(_selected),
            emptyStateTitle: widget.emptyStateTitle,
            onEventTap: widget.onEventTap,
          ),
      ],
    );
  }
}
