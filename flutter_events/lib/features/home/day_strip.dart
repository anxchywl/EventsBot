import 'dart:async';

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
class DayStrip extends StatefulWidget {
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

  // null for all of them
  final ValueChanged<DateTime?> onChoose;

  @override
  State<DayStrip> createState() => _DayStripState();
}

class _DayStripState extends State<DayStrip> {
  final _chosenDay = GlobalKey();
  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  void _choose(DateTime? day) {
    HapticFeedback.selectionClick();
    widget.onChoose(day);
  }

  // the way back takes room from the days, the last one may be left outside
  void _keepChosenInView() => WidgetsBinding.instance.addPostFrameCallback((_) {
    final day = _chosenDay.currentContext;
    if (!mounted) return;
    if (day == null) return _backToStart();
    unawaited(
      Scrollable.ensureVisible(
        day,
        duration: NumerMotion.of(context, NumerMotion.base),
        curve: NumerMotion.enter,
        alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
      ),
    );
  });

  // what the button had pushed aside
  void _backToStart() {
    if (!_scroll.hasClients || _scroll.offset >= _slot) return;
    unawaited(
      _scroll.animateTo(
        0,
        duration: NumerMotion.fast,
        curve: NumerMotion.enter,
      ),
    );
  }

  @override
  Widget build(BuildContext context) => MediaQuery.withClampedTextScaling(
    maxScaleFactor: 1.3,
    child: Row(
      children: [
        AnimatedSize(
          duration: NumerMotion.of(context, NumerMotion.slow),
          curve: NumerMotion.enter,
          alignment: AlignmentDirectional.centerStart,
          onEnd: _keepChosenInView,
          child: widget.chosen == null ? const SizedBox.shrink() : _all(),
        ),
        Expanded(
          child: SingleChildScrollView(
            controller: _scroll,
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: NumerSpace.sm + 2),
            child: Row(
              children: [
                for (var index = 0; index < stripDays; index++)
                  _day(context, dayAfter(widget.today, index)),
              ],
            ),
          ),
        ),
      ],
    ),
  );

  // stays while the days are swiped
  Widget _all() => NumerPressable(
    onTap: () => _choose(null),
    child: Padding(
      padding: const EdgeInsetsDirectional.fromSTEB(
        NumerSpace.lg,
        NumerSpace.sm,
        NumerSpace.xs,
        NumerSpace.sm,
      ),
      // built like a day, so it stands on the line of the numbers
      child: Column(
        spacing: NumerSpace.xs,
        children: [
          Text('', style: context.text.label),
          SizedBox(
            height: _circle,
            child: Center(
              widthFactor: 1,
              child: Text(
                EventsL10n.current.all,
                style: context.text.heading.copyWith(
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
            ),
          ),
          const SizedBox(height: _dot),
        ],
      ),
    ),
  );

  Widget _day(BuildContext context, DateTime day) {
    final scheme = Theme.of(context).colorScheme;
    final isChosen = day == widget.chosen;
    final isBusy = widget.busy.contains(day);
    final duration = NumerMotion.of(context, NumerMotion.slow);
    final name = longDay(day);
    return NumerPressable(
      semanticLabel: isBusy ? EventsL10n.current.dayWithEvents(name) : name,
      selected: isChosen,
      onTap: () => _choose(isChosen ? null : day),
      child: SizedBox(
        key: isChosen ? _chosenDay : null,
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
