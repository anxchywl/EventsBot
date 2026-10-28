import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:intl/intl.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';

const double _cell = 48;
const double _circle = 44;
const double _faint = 0.38;

// picks one day inside the sheet that asks for it
class EventDatePane extends StatefulWidget {
  const EventDatePane({
    super.key,
    required this.picked,
    required this.first,
    required this.last,
    required this.onPick,
  });

  final DateTime? picked;
  final DateTime first;
  final DateTime last;
  final ValueChanged<DateTime> onPick;

  @override
  State<EventDatePane> createState() => _EventDatePaneState();
}

class _EventDatePaneState extends State<EventDatePane> {
  late DateTime _month = _opening;

  // a day of an old event is shown only within what can be picked
  DateTime get _opening {
    final picked = widget.picked;
    final shown = picked == null || picked.isBefore(widget.first)
        ? widget.first
        : picked.isAfter(widget.last)
        ? widget.last
        : picked;
    return DateTime(shown.year, shown.month);
  }

  void _turn(int by) =>
      setState(() => _month = DateTime(_month.year, _month.month + by));

  @override
  Widget build(BuildContext context) {
    final lead = _month.weekday - DateTime.monday;
    final length = DateTime(_month.year, _month.month + 1, 0).day;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        _title(context),
        _weekdays(context),
        for (var from = 1 - lead; from <= length; from += 7)
          Row(
            children: [
              for (var date = from; date < from + 7; date++)
                Expanded(
                  child: SizedBox(
                    height: _cell,
                    child: date < 1 || date > length
                        ? null
                        : _day(
                            context,
                            DateTime(_month.year, _month.month, date),
                          ),
                  ),
                ),
            ],
          ),
      ],
    );
  }

  Widget _title(BuildContext context) {
    final strings = EventsL10n.current;
    final locale = strings.localeName;
    final hasYear = _month.year != widget.first.year;
    final name = DateFormat(hasYear ? 'LLLL y' : 'LLLL', locale).format(_month);
    final first = DateTime(widget.first.year, widget.first.month);
    final last = DateTime(widget.last.year, widget.last.month);
    return Row(
      children: [
        Expanded(
          child: Semantics(
            liveRegion: true,
            child: Text(
              toBeginningOfSentenceCase(name, locale),
              style: context.text.heading,
            ),
          ),
        ),
        _arrow(
          context,
          Icons.chevron_left_rounded,
          MaterialLocalizations.of(context).previousMonthTooltip,
          _month.isAfter(first) ? () => _turn(-1) : null,
        ),
        _arrow(
          context,
          Icons.chevron_right_rounded,
          MaterialLocalizations.of(context).nextMonthTooltip,
          _month.isBefore(last) ? () => _turn(1) : null,
        ),
      ],
    );
  }

  Widget _arrow(
    BuildContext context,
    IconData icon,
    String label,
    VoidCallback? onTap,
  ) => NumerPressable(
    semanticLabel: label,
    onTap: onTap,
    child: SizedBox.square(
      dimension: _cell,
      child: Icon(
        icon,
        color: Theme.of(
          context,
        ).colorScheme.onSurface.withValues(alpha: onTap == null ? _faint : 1),
      ),
    ),
  );

  Widget _weekdays(BuildContext context) => ExcludeSemantics(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: NumerSpace.xs),
      child: Row(
        children: [
          for (var index = 0; index < 7; index++)
            Expanded(
              child: Text(
                MaterialLocalizations.of(
                  context,
                ).narrowWeekdays[(DateTime.monday + index) % 7],
                textAlign: TextAlign.center,
                style: context.text.micro,
              ),
            ),
        ],
      ),
    ),
  );

  Widget _day(BuildContext context, DateTime day) {
    final scheme = Theme.of(context).colorScheme;
    final isPicked = day == widget.picked;
    final isOpen = !day.isBefore(widget.first) && !day.isAfter(widget.last);
    return NumerPressable(
      semanticLabel: longDay(day),
      selected: isPicked,
      onTap: isOpen
          ? () {
              HapticFeedback.selectionClick();
              widget.onPick(day);
            }
          : null,
      child: Center(
        child: Container(
          width: _circle,
          height: _circle,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: isPicked ? scheme.primary : null,
          ),
          child: FittedBox(
            child: Text(
              '${day.day}',
              style: context.text.item.copyWith(
                color: isPicked
                    ? scheme.onPrimary
                    : scheme.onSurface.withValues(alpha: isOpen ? 1 : _faint),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
