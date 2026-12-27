part of '../event_manager_screen.dart';

class _SummaryBody extends StatelessWidget {
  const _SummaryBody({required this.summary});

  final AnalyticsSummary summary;

  int _int(String key) => (summary[key] ?? 0).toInt();

  @override
  Widget build(BuildContext context) {
    final total = _int('total_events');
    final approved = _int('approved');
    final pending = _int('pending_review');
    final rejected = _int('rejected');
    final avgRating = summary['average_event_rating'];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            SizedBox(
              width: 92,
              height: 92,
              child: CustomPaint(
                painter: _DonutPainter(
                  track: AppColors.of(context).lightGrey,
                  segments: [
                    _DonutSegment(
                      value: approved,
                      color: AppColors.of(context).success,
                    ),
                    _DonutSegment(
                      value: pending,
                      color: AppColors.of(context).orange,
                    ),
                    _DonutSegment(
                      value: rejected,
                      color: AppColors.of(context).error,
                    ),
                  ],
                ),
                child: Center(
                  child: Text(
                    '$total',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.lg),
            Expanded(
              child: Column(
                children: [
                  _MetricRow(
                    label: EventsL10n.current.approvedLabel,
                    value: approved,
                    color: AppColors.of(context).success,
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  _MetricRow(
                    label: EventsL10n.current.pending,
                    value: pending,
                    color: AppColors.of(context).orange,
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  _MetricRow(
                    label: EventsL10n.current.rejected,
                    value: rejected,
                    color: AppColors.of(context).error,
                  ),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.lg),
        _StatGrid(
          stats: [
            _Stat(
              EventsL10n.current.publishedThisWeek,
              '${_int('published_this_week')}',
            ),
            _Stat(
              EventsL10n.current.upcomingEvents,
              '${_int('upcoming_events')}',
            ),
            _Stat(
              EventsL10n.current.eventViews,
              _compact(_int('total_event_views')),
            ),
            _Stat(
              EventsL10n.current.registrationClicks,
              '${_int('total_registration_clicks')}',
            ),
            _Stat(
              EventsL10n.current.totalFavorites,
              '${_int('total_favorites')}',
            ),
            _Stat(
              EventsL10n.current.avgRating,
              avgRating == null ? '—' : formatDecimal(avgRating),
            ),
          ],
        ),
      ],
    );
  }
}
