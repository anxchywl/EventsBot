import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import 'event_lists.dart';

const _rows = 7;
const _rowsOfFirstDay = 2;

// the rows of a list that has no events to show yet
class EventListSkeleton extends StatelessWidget {
  const EventListSkeleton.upcoming({super.key})
    : _hasDays = true,
      _hasStatus = false;
  const EventListSkeleton.past({super.key})
    : _hasDays = false,
      _hasStatus = false;
  const EventListSkeleton.mine({super.key})
    : _hasDays = false,
      _hasStatus = true;

  final bool _hasDays;
  final bool _hasStatus;

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: NumerSpace.lg),
      child: Column(
        children: [
          for (var row = 0; row < _rows; row++)
            if (_hasDays) ...[
              if (row == 0 || row == _rowsOfFirstDay) const _DayTitle(),
              const _Row(),
            ] else
              _Line(hasStatus: _hasStatus),
        ],
      ),
    ),
  );
}

class _DayTitle extends StatelessWidget {
  const _DayTitle();

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: NumerSpace.xl, bottom: NumerSpace.xs),
    child: NumerSkeletonLine(dayTitleStyle(context), share: 0.4),
  );
}

class _Row extends StatelessWidget {
  const _Row();

  @override
  Widget build(BuildContext context) => MediaQuery.withClampedTextScaling(
    maxScaleFactor: eventRowMaxTextScale,
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: eventRowInset),
      child: Row(
        spacing: NumerSpace.lg,
        children: [
          Expanded(child: Builder(builder: _content)),
          const _Cover(),
        ],
      ),
    ),
  );

  Widget _content(BuildContext context) => Row(
    spacing: NumerSpace.lg,
    children: [
      SizedBox(
        width: MediaQuery.textScalerOf(context).scale(eventTimeWidth),
        child: const _Lines(first: 0.9, second: 0.7),
      ),
      const Expanded(child: _Lines(first: 0.9, second: 0.6)),
    ],
  );
}

class _Line extends StatelessWidget {
  const _Line({required this.hasStatus});

  final bool hasStatus;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: eventLineInset),
    child: Row(
      spacing: NumerSpace.lg,
      children: [
        const Expanded(child: _Lines(first: 0.7, second: 0.3)),
        if (hasStatus)
          NumerSkeletonLine(context.text.label, width: 64)
        else
          const _Cover(),
      ],
    ),
  );
}

class _Lines extends StatelessWidget {
  const _Lines({required this.first, required this.second});

  final double first;
  final double second;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      NumerSkeletonLine(context.text.heading, share: first),
      NumerSkeletonLine(context.text.label, share: second),
    ],
  );
}

class _Cover extends StatelessWidget {
  const _Cover();

  @override
  Widget build(BuildContext context) => const NumerSkeletonBox(
    width: eventCoverSide,
    height: eventCoverSide,
    radius: NumerRadius.lg,
  );
}
