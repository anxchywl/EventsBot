import 'package:flutter/material.dart';
import 'package:numer_ui/compat.dart';

const _donut = 92.0;
const _tile = 82.0;
const _wideGrid = 520.0;
const _chart = 56.0;
const _bar = 8.0;
const _top = 3;

TextStyle _body(BuildContext context) => AppTextStyles.of(context).bodyMedium;
TextStyle _small(BuildContext context) => AppTextStyles.of(context).bodySmall;

// tiles with a number each, the first may take a whole row
class StatGridSkeleton extends StatelessWidget {
  const StatGridSkeleton({
    super.key,
    required this.count,
    this.isFirstWide = false,
    this.canBeWide = true,
  });

  final int count;
  final bool isFirstWide;

  // three in a row where there is room
  final bool canBeWide;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final columns = canBeWide && box.maxWidth >= _wideGrid ? 3 : 2;
      const gap = NumerSpace.sm;
      final width = (box.maxWidth - gap * (columns - 1)) / columns;
      return Wrap(
        spacing: gap,
        runSpacing: gap,
        children: [
          for (var index = 0; index < count; index++)
            NumerSkeletonBox(
              width: isFirstWide && index == 0 ? width * 2 + gap : width,
              height: _tile,
              radius: NumerRadius.md,
            ),
        ],
      );
    },
  );
}

// a label with its number over a bar
class MeterSkeleton extends StatelessWidget {
  const MeterSkeleton({super.key, this.hasCaption = false});

  final bool hasCaption;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      _LabelAndNumber(_body(context)),
      const SizedBox(height: 5),
      const NumerSkeletonBox(width: double.infinity, height: _bar),
      if (hasCaption) ...[
        const SizedBox(height: 4),
        NumerSkeletonLine(_small(context), share: 0.6),
      ],
    ],
  );
}

class _LabelAndNumber extends StatelessWidget {
  const _LabelAndNumber(this.style);

  final TextStyle style;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(child: NumerSkeletonLine(style, share: 0.5)),
      NumerSkeletonLine(style, width: 32),
    ],
  );
}

class SummarySkeleton extends StatelessWidget {
  const SummarySkeleton({super.key});

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Column(
      spacing: NumerSpace.lg,
      children: [
        Row(
          spacing: NumerSpace.lg,
          children: [
            const NumerSkeletonBox.circle(_donut),
            Expanded(
              child: Column(
                spacing: NumerSpace.sm,
                children: [
                  for (var row = 0; row < _top; row++)
                    _LabelAndNumber(_body(context)),
                ],
              ),
            ),
          ],
        ),
        const StatGridSkeleton(count: 6),
      ],
    ),
  );
}

class ModerationSkeleton extends StatelessWidget {
  const ModerationSkeleton({super.key});

  @override
  Widget build(BuildContext context) => const NumerSkeletonShape(
    child: Column(
      spacing: NumerSpace.lg,
      children: [
        Column(
          spacing: NumerSpace.sm,
          children: [MeterSkeleton(), MeterSkeleton(), MeterSkeleton()],
        ),
        StatGridSkeleton(count: 4),
      ],
    ),
  );
}

// the numbers of one event and its first steps
class ModerationHistorySkeleton extends StatelessWidget {
  const ModerationHistorySkeleton({super.key, this.canBeWide = true});

  final bool canBeWide;

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Column(
      children: [
        StatGridSkeleton(count: 4, canBeWide: canBeWide),
        const SizedBox(height: NumerSpace.lg),
        NumerSkeletonLine(_body(context), share: 0.5),
        const SizedBox(height: NumerSpace.md),
        for (var step = 0; step < 2; step++)
          Padding(
            padding: EdgeInsets.only(bottom: step == 0 ? NumerSpace.md : 0),
            child: Row(
              spacing: NumerSpace.lg,
              children: [
                const NumerSkeletonBox.circle(10),
                Expanded(
                  child: Column(
                    children: [
                      NumerSkeletonLine(_body(context), share: 0.4),
                      const SizedBox(height: 2),
                      NumerSkeletonLine(_small(context), share: 0.3),
                    ],
                  ),
                ),
              ],
            ),
          ),
      ],
    ),
  );
}

class EngagementSkeleton extends StatelessWidget {
  const EngagementSkeleton({super.key, this.canBeWide = true});

  final bool canBeWide;

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Column(
      children: [
        StatGridSkeleton(count: 5, isFirstWide: true, canBeWide: canBeWide),
        const SizedBox(height: NumerSpace.lg),
        NumerSkeletonLine(
          _body(context),
          share: 0.4,
          alignment: Alignment.center,
        ),
        const SizedBox(height: NumerSpace.sm),
        const NumerSkeletonBox(width: double.infinity, height: _chart),
        const SizedBox(height: NumerSpace.xs),
        NumerSkeletonLine(_small(context), share: 0.5),
      ],
    ),
  );
}

// the first three of a ranking and the way to all of them
class RankingSkeleton extends StatelessWidget {
  const RankingSkeleton({super.key});

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Column(
      children: [
        for (var row = 0; row < _top; row++)
          Padding(
            padding: EdgeInsets.only(top: row == 0 ? 0 : NumerSpace.sm),
            child: Row(
              children: [
                SizedBox(
                  width: 20,
                  child: NumerSkeletonLine(_body(context), width: 8),
                ),
                Expanded(child: _LabelAndNumber(_body(context))),
              ],
            ),
          ),
        const _ShowAll(),
      ],
    ),
  );
}

class BreakdownSkeleton extends StatelessWidget {
  const BreakdownSkeleton({super.key});

  @override
  Widget build(BuildContext context) => const NumerSkeletonShape(
    child: Column(
      children: [
        Column(
          spacing: NumerSpace.md,
          children: [
            MeterSkeleton(hasCaption: true),
            MeterSkeleton(hasCaption: true),
            MeterSkeleton(hasCaption: true),
          ],
        ),
        _ShowAll(),
      ],
    ),
  );
}

class RatingsSkeleton extends StatelessWidget {
  const RatingsSkeleton({super.key, required this.hasRanking});

  final bool hasRanking;

  @override
  Widget build(BuildContext context) {
    final average = Theme.of(context).textTheme.headlineMedium;
    return Column(
      children: [
        NumerSkeletonShape(
          child: Column(
            children: [
              Row(
                children: [
                  Expanded(child: NumerSkeletonLine(average, share: 0.4)),
                  NumerSkeletonLine(_body(context), width: 72),
                ],
              ),
              const SizedBox(height: NumerSpace.md),
              for (var star = 0; star < 5; star++)
                const Padding(
                  padding: EdgeInsets.only(bottom: NumerSpace.sm),
                  child: MeterSkeleton(),
                ),
              if (hasRanking) ...[
                const SizedBox(height: NumerSpace.md),
                NumerSkeletonLine(
                  _body(context),
                  share: 0.4,
                  alignment: Alignment.center,
                ),
                const SizedBox(height: NumerSpace.sm),
              ] else ...[
                const SizedBox(height: NumerSpace.xs),
                const _ShowAll(),
              ],
            ],
          ),
        ),
        if (hasRanking) const RankingSkeleton(),
      ],
    );
  }
}

class _ShowAll extends StatelessWidget {
  const _ShowAll();

  @override
  Widget build(BuildContext context) => SizedBox(
    height: kMinInteractiveDimension,
    child: Center(child: NumerSkeletonLine(_body(context), width: 64)),
  );
}

// a place in a full ranking
class RankTileSkeleton extends StatelessWidget {
  const RankTileSkeleton({super.key});

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: NumerSpace.sm),
      child: Row(
        children: [
          SizedBox(
            width: 24,
            child: NumerSkeletonLine(_body(context), width: 8),
          ),
          Expanded(child: _LabelAndNumber(_body(context))),
        ],
      ),
    ),
  );
}

class EventOptionSkeleton extends StatelessWidget {
  const EventOptionSkeleton({super.key});

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: NumerSpace.sm),
      title: NumerSkeletonLine(AppTextStyles.of(context).bodyLarge, share: 0.7),
      subtitle: NumerSkeletonLine(_small(context), share: 0.5),
      trailing: NumerSkeletonLine(_small(context), width: 64),
    ),
  );
}

class ReviewCardSkeleton extends StatelessWidget {
  const ReviewCardSkeleton({super.key});

  @override
  Widget build(BuildContext context) => NumerSkeletonShape(
    child: Container(
      margin: const EdgeInsets.only(bottom: NumerSpace.sm),
      padding: const EdgeInsets.all(NumerSpace.md),
      decoration: BoxDecoration(
        color: AppColors.of(context).fieldBackground,
        borderRadius: AppSpacing.borderRadiusMd,
      ),
      child: Column(
        children: [
          Row(
            spacing: NumerSpace.sm,
            children: [
              const NumerSkeletonBox.circle(44),
              Expanded(
                child: Column(
                  children: [
                    NumerSkeletonLine(_body(context), share: 0.5),
                    NumerSkeletonLine(_small(context), share: 0.3),
                  ],
                ),
              ),
              NumerSkeletonLine(_body(context), width: 90),
            ],
          ),
          const SizedBox(height: NumerSpace.sm),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: NumerSpace.sm),
            child: NumerSkeletonLine(_body(context), share: 0.9),
          ),
          const SizedBox(height: NumerSpace.xs),
          NumerSkeletonLine(
            _small(context),
            width: 72,
            alignment: Alignment.centerRight,
          ),
        ],
      ),
    ),
  );
}
