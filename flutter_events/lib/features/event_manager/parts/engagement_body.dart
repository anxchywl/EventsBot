part of '../event_manager_screen.dart';

class _EngagementBody extends StatelessWidget {
  const _EngagementBody({required this.data});

  final AnalyticsEngagement data;

  @override
  Widget build(BuildContext context) {
    final t = data.totals;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _StatGrid(
          stats: [
            _Stat(EventsL10n.current.eventViews, _compact(t.views), span: 2),
            _Stat(EventsL10n.current.registrationClicks, '${t.registerClicks}'),
            _Stat(EventsL10n.current.shares, '${t.shareClicks}'),
            _Stat(EventsL10n.current.reminders, '${t.reminderCreates}'),
            _Stat(EventsL10n.current.totalFavorites, '${t.favoritesAdded}'),
          ],
        ),
        const SizedBox(height: AppSpacing.lg),
        _ViewsOverTime(points: data.viewsOverTime),
      ],
    );
  }
}

/// Views-over-time with a peak/total readout so the trend is actually legible,
/// plus a clean empty state when nothing was logged in the window.
class _ViewsOverTime extends StatelessWidget {
  const _ViewsOverTime({required this.points});

  final List<TrendPoint> points;

  @override
  Widget build(BuildContext context) {
    final total = points.fold<int>(0, (a, p) => a + p.count);
    TrendPoint? peak;
    for (final p in points) {
      if (peak == null || p.count > peak.count) peak = p;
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
          _EmptyInsight(
            icon: Icons.show_chart,
            text: EventsL10n.current.noActivityInPeriod,
          )
        else ...[
          SizedBox(height: 56, child: _Sparkline(points: points)),
          const SizedBox(height: AppSpacing.xs),
          if (peak != null)
            Text(
              EventsL10n.current.peakSummary(
                peak.count,
                formatIsoDate(peak.date),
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

class _RatingsBody extends StatelessWidget {
  const _RatingsBody({
    required this.data,
    required this.filters,
    this.showRankings = true,
    this.eventId,
  });

  final AnalyticsRatings data;
  final AnalyticsFilters filters;
  final bool showRankings;
  final int? eventId;

  @override
  Widget build(BuildContext context) {
    if (data.totalReviews == 0) {
      return _EmptyInsight(
        icon: Icons.star_border,
        text: EventsL10n.current.nothingYet,
      );
    }
    final total = data.totalReviews;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            Text(
              switch (data.average) {
                final value? => formatDecimal(value),
                null => '—',
              },
              style: Theme.of(
                context,
              ).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(width: AppSpacing.sm),
            Icon(Icons.star, color: AppColors.of(context).primary, size: 20),
            const Spacer(),
            Text(
              EventsL10n.current.reviewCount(total),
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(color: AppColors.of(context).grey),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.md),
        for (var star = 5; star >= 1; star--) ...[
          _BarInsight(
            label: '★ $star',
            value: data.distribution['$star'] ?? 0,
            share: total == 0 ? 0 : (data.distribution['$star'] ?? 0) / total,
          ),
          const SizedBox(height: AppSpacing.sm),
        ],
        // "View reviews" button when a single event is pinned
        if (eventId != null) ...[
          const SizedBox(height: AppSpacing.xs),
          _ShowAllButton(
            label: EventsL10n.current.viewReviews,
            onTap: () => _showReviewsSheet(context, eventId!),
          ),
        ],
        if (showRankings && data.eventsWithZeroReviews > 0) ...[
          const SizedBox(height: AppSpacing.xs),
          _InlineFact(
            label: EventsL10n.current.zeroReviews,
            value: '${data.eventsWithZeroReviews}',
            boldValue: false,
          ),
        ],
        // top-rated ranking is cross-event and hidden for a pinned event
        if (showRankings) ...[
          const SizedBox(height: AppSpacing.md),
          SizedBox(
            width: double.infinity,
            child: Text(
              EventsL10n.current.topRated,
              textAlign: TextAlign.center,
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          _RankedList(rows: data.topRated.take(3).toList(), ratingStyle: true),
          if (data.topRated.length >= 3)
            _ShowAllButton(
              onTap: () => showRankingSheet(
                context: context,
                title: EventsL10n.current.topRated,
                loadPage: (offset, limit) async {
                  final page = await fetchAnalyticsTop(
                    filters,
                    metric: 'rated',
                    limit: limit,
                    offset: offset,
                  );
                  return page
                      .map(
                        (e) => RankRow(
                          label: e.title,
                          value: formatDecimal(e.value),
                          caption: e.count == null
                              ? null
                              : EventsL10n.current.reviewCount(e.count!),
                        ),
                      )
                      .toList();
                },
              ),
            ),
        ],
      ],
    );
  }

  Future<void> _showReviewsSheet(BuildContext context, int id) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: AppColors.of(context).transparent,
      builder: (_) => _ReviewsSheet(eventId: id),
    );
  }
}
