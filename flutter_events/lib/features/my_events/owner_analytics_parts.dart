part of 'owner_analytics_screen.dart';

class _OwnerStat {
  const _OwnerStat(this.label, this.value, {this.span = 1});

  final String label;
  final Object value;
  final int span;
}

// the three cards of the page, their titles are always the same
class _OwnerAnalyticsSkeleton extends StatelessWidget {
  const _OwnerAnalyticsSkeleton();

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return Column(
      spacing: AppSpacing.lg,
      children: [
        _card(
          context,
          strings.moderationHealth,
          const ModerationHistorySkeleton(canBeWide: false),
        ),
        _card(
          context,
          strings.engagement,
          const EngagementSkeleton(canBeWide: false),
        ),
        _card(context, strings.ratings, const _OwnerRatingsSkeleton()),
      ],
    );
  }

  Widget _card(BuildContext context, String title, Widget content) => AppCard(
    padding: const EdgeInsets.all(AppSpacing.md),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: AppSpacing.md,
      children: [
        Text(
          title,
          textAlign: TextAlign.center,
          style: AppTextStyles.of(context).titleMedium,
        ),
        content,
      ],
    ),
  );
}

class _OwnerRatingsSkeleton extends StatelessWidget {
  const _OwnerRatingsSkeleton();

  @override
  Widget build(BuildContext context) {
    final styles = AppTextStyles.of(context);
    return NumerSkeletonShape(
      child: Column(
        children: [
          NumerSkeletonLine(styles.titleLarge, width: 72),
          const SizedBox(height: AppSpacing.xs),
          NumerSkeletonLine(styles.bodySmall, width: 64),
          const SizedBox(height: AppSpacing.md),
          for (var score = 0; score < 5; score++)
            Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.xs),
              child: Row(
                spacing: AppSpacing.sm,
                children: [
                  NumerSkeletonLine(
                    DefaultTextStyle.of(context).style,
                    width: 16,
                  ),
                  const Expanded(child: NumerSkeletonBox(height: 6)),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _OwnerStatGrid extends StatelessWidget {
  const _OwnerStatGrid({required this.stats});

  final List<_OwnerStat> stats;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        const spacing = AppSpacing.sm;
        final width = (constraints.maxWidth - spacing) / 2;
        return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: [
            for (final stat in stats)
              SizedBox(
                width: width * stat.span + (stat.span - 1) * spacing,
                child: Container(
                  constraints: const BoxConstraints(minHeight: 82),
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                    vertical: AppSpacing.sm,
                  ),
                  decoration: BoxDecoration(
                    color: AppColors.of(context).fieldBackground,
                    borderRadius: AppSpacing.borderRadiusMd,
                  ),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Text(
                        '${stat.value}',
                        style: AppTextStyles.of(
                          context,
                        ).bodyLarge.copyWith(fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        stat.label,
                        textAlign: TextAlign.center,
                        style: AppTextStyles.of(
                          context,
                        ).bodySmall.copyWith(color: AppColors.of(context).grey),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        );
      },
    );
  }
}

class _OwnerViewsOverTime extends StatelessWidget {
  const _OwnerViewsOverTime({required this.points});

  final List<dynamic> points;

  @override
  Widget build(BuildContext context) {
    final counts = points
        .map(
          (point) =>
              ((point as Map<String, dynamic>)['count'] as num).toDouble(),
        )
        .toList();
    final total = counts.fold<double>(0, (sum, count) => sum + count);
    Map<String, dynamic>? peak;
    for (final point in points.cast<Map<String, dynamic>>()) {
      if (peak == null || (point['count'] as num) > (peak['count'] as num)) {
        peak = point;
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: double.infinity,
          child: Text(
            EventsL10n.current.viewsOverTime,
            textAlign: TextAlign.center,
            style: AppTextStyles.of(
              context,
            ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        if (total == 0)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.md),
            child: Center(
              child: Text(
                EventsL10n.current.noActivityInPeriod,
                style: AppTextStyles.of(
                  context,
                ).bodyMedium.copyWith(color: AppColors.of(context).grey),
              ),
            ),
          )
        else ...[
          SizedBox(
            width: double.infinity,
            height: 56,
            child: CustomPaint(
              size: Size.infinite,
              painter: _OwnerTrendPainter(
                counts,
                AppColors.of(context).primary,
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          if (peak != null)
            Text(
              EventsL10n.current.peakSummary(
                (peak['count'] as num).toInt(),
                formatIsoDate(peak['date'] as String),
              ),
              style: AppTextStyles.of(
                context,
              ).bodySmall.copyWith(color: AppColors.of(context).grey),
            ),
        ],
      ],
    );
  }
}

class _OwnerTrendPainter extends CustomPainter {
  const _OwnerTrendPainter(this.points, this.color);

  final List<double> points;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    if (points.length < 2) return;
    final maximum = points.fold<double>(0, (a, b) => a > b ? a : b);
    final dx = size.width / (points.length - 1);
    final baseline = size.height - 1;
    final path = Path();
    for (var i = 0; i < points.length; i++) {
      final x = dx * i;
      final y = maximum == 0
          ? baseline
          : baseline - (points[i] / maximum) * (size.height - 2);
      if (i == 0) {
        path.moveTo(x, y);
      } else {
        path.lineTo(x, y);
      }
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..strokeWidth = 2
        ..strokeCap = StrokeCap.round
        ..style = PaintingStyle.stroke,
    );
  }

  @override
  bool shouldRepaint(covariant _OwnerTrendPainter oldDelegate) =>
      !listEquals(oldDelegate.points, points) || oldDelegate.color != color;
}

class _OwnerTimelineEntry extends StatelessWidget {
  const _OwnerTimelineEntry({required this.entry, required this.isLast});

  final Map<String, dynamic> entry;
  final bool isLast;

  @override
  Widget build(BuildContext context) {
    final action = entry['action'] as String;
    final color = _actionColor(context, action);
    final actor = entry['actor_name'] as String?;
    final comment = entry['comment'] as String?;
    final createdAt = entry['created_at'] as String;

    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 24,
            child: Column(
              children: [
                const SizedBox(height: 4),
                Container(
                  width: 10,
                  height: 10,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                  ),
                ),
                if (!isLast)
                  Expanded(
                    child: Container(
                      width: 2,
                      color: AppColors.of(context).lightGrey,
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Padding(
              padding: EdgeInsets.only(bottom: isLast ? 0 : AppSpacing.md),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          _actionLabel(action),
                          style: AppTextStyles.of(context).bodyMedium.copyWith(
                            color: color,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      Text(
                        _formatDateTime(createdAt),
                        style: AppTextStyles.of(
                          context,
                        ).bodySmall.copyWith(color: AppColors.of(context).grey),
                      ),
                    ],
                  ),
                  if (actor != null) ...[
                    const SizedBox(height: 2),
                    Text(
                      actor,
                      style: AppTextStyles.of(
                        context,
                      ).bodySmall.copyWith(color: AppColors.of(context).grey),
                    ),
                  ],
                  if (comment?.isNotEmpty == true) ...[
                    const SizedBox(height: AppSpacing.xs),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.symmetric(
                        horizontal: AppSpacing.md,
                        vertical: AppSpacing.sm,
                      ),
                      decoration: BoxDecoration(
                        color: AppColors.of(context).fieldBackground,
                        borderRadius: AppSpacing.borderRadiusMd,
                      ),
                      child: Text(
                        comment!,
                        style: AppTextStyles.of(context).bodyMedium,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  static Color _actionColor(BuildContext context, String action) {
    return switch (action) {
      'approved' || 'restored' => AppColors.of(context).success,
      'rejected' || 'cancelled' => AppColors.of(context).error,
      'needs_changes' => AppColors.of(context).orange,
      'submitted' || 'resubmitted' => AppColors.of(context).primary,
      _ => AppColors.of(context).grey,
    };
  }

  static String _actionLabel(String action) {
    return switch (action) {
      'approved' => EventsL10n.current.approvedLabel,
      'rejected' => EventsL10n.current.rejectedLabel,
      'needs_changes' => EventsL10n.current.needsChangesLabel,
      'submitted' => EventsL10n.current.submittedAction,
      'resubmitted' => EventsL10n.current.resubmitted,
      'cancelled' => EventsL10n.current.cancelledLabel,
      'archived' => EventsL10n.current.archivedLabel,
      'restored' => EventsL10n.current.restoredAction,
      'edited' => EventsL10n.current.editedAction,
      _ => action,
    };
  }

  static String _formatDateTime(String value) {
    final date = DateTime.tryParse(value)?.toLocal();
    return date == null ? value : formatDateTime(date);
  }
}

class _OwnerRatingsSummary extends StatelessWidget {
  const _OwnerRatingsSummary({
    required this.average,
    required this.total,
    required this.distribution,
  });

  final Object? average;
  final Object total;
  final Map<String, dynamic> distribution;

  @override
  Widget build(BuildContext context) {
    final totalCount = (total as num).toInt();
    return Column(
      children: [
        Text(
          '${formatDecimal(average as num)} / 5',
          style: AppTextStyles.of(context).titleLarge,
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          EventsL10n.current.reviewCount(totalCount),
          style: AppTextStyles.of(context).bodySmall,
        ),
        const SizedBox(height: AppSpacing.md),
        for (var score = 5; score >= 1; score--)
          Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.xs),
            child: Row(
              children: [
                SizedBox(width: 16, child: Text('$score')),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: LinearProgressIndicator(
                    value: totalCount == 0
                        ? 0
                        : ((distribution['$score'] as num?) ?? 0) / totalCount,
                    minHeight: 6,
                    borderRadius: AppSpacing.borderRadiusSm,
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}
