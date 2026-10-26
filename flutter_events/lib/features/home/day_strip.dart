import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:intl/intl.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';

const stripDays = 14;
const double _slot = 52;
const double _circle = 38;
const double _dot = 6;

// the days ahead in one line, a chosen one leaves only its events below
class DayStrip extends StatelessWidget {
  const DayStrip({
    super.key,
    required this.today,
    required this.chosen,
    required this.busy,
    required this.onChoose,
  });

  final DateTime today;
  final DateTime? chosen;

  // the days with events
  final Set<DateTime> busy;

  // null when the chosen day is tapped again
  final ValueChanged<DateTime?> onChoose;

  @override
  Widget build(BuildContext context) => MediaQuery.withClampedTextScaling(
    maxScaleFactor: 1.3,
    child: SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: NumerSpace.sm + 2),
      child: Row(
        children: [
          for (var index = 0; index < stripDays; index++)
            _day(context, dayAfter(today, index)),
        ],
      ),
    ),
  );

  Widget _day(BuildContext context, DateTime day) {
    final scheme = Theme.of(context).colorScheme;
    final isChosen = day == chosen;
    final isBusy = busy.contains(day);
    final duration = NumerMotion.of(context, NumerMotion.slow);
    final name = longDay(day);
    return NumerPressable(
      semanticLabel: isBusy ? EventsL10n.current.dayWithEvents(name) : name,
      selected: isChosen,
      onTap: () {
        HapticFeedback.selectionClick();
        onChoose(isChosen ? null : day);
      },
      child: SizedBox(
        width: _slot,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: NumerSpace.sm),
          child: Column(
            spacing: NumerSpace.xs,
            children: [
              Text(
                DateFormat.E(EventsL10n.current.localeName).format(day),
                maxLines: 1,
                style: context.text.label,
              ),
              AnimatedContainer(
                duration: duration,
                curve: NumerMotion.enter,
                width: _circle,
                height: _circle,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: scheme.primary.withValues(alpha: isChosen ? 1 : 0),
                ),
                child: AnimatedDefaultTextStyle(
                  duration: duration,
                  style: context.text.heading.copyWith(
                    color: isChosen ? scheme.onPrimary : scheme.onSurface,
                  ),
                  child: Text('${day.day}'),
                ),
              ),
              AnimatedOpacity(
                opacity: isBusy ? 1 : 0,
                duration: duration,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: scheme.primary,
                  ),
                  child: const SizedBox.square(dimension: _dot),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
