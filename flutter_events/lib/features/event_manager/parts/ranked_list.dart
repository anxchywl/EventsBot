part of '../event_manager_screen.dart';

/// Most-viewed panel body: top 3 inline + "Show all" (server-paginated).
class _TopViewedBody extends StatelessWidget {
  const _TopViewedBody({required this.rows, required this.filters});

  final List<RankedEvent> rows;
  final AnalyticsFilters filters;

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) {
      return _EmptyInsight(
        icon: Icons.insights_outlined,
        text: EventsL10n.current.nothingYet,
      );
    }
    return Column(
      children: [
        _RankedList(rows: rows.take(3).toList()),
        if (rows.length >= 3)
          _ShowAllButton(
            onTap: () => showRankingSheet(
              context: context,
              title: EventsL10n.current.mostViewed,
              loadPage: (offset, limit) async {
                final page = await fetchAnalyticsTop(
                  filters,
                  metric: 'views',
                  limit: limit,
                  offset: offset,
                );
                return page
                    .map(
                      (e) => RankRow(
                        label: e.title,
                        value: _compact(e.value.toInt()),
                      ),
                    )
                    .toList();
              },
            ),
          ),
      ],
    );
  }
}

class _RankedList extends StatelessWidget {
  const _RankedList({required this.rows, this.ratingStyle = false});

  final List<RankedEvent> rows;
  final bool ratingStyle;

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) {
      return _EmptyInsight(
        icon: Icons.insights_outlined,
        text: EventsL10n.current.nothingYet,
      );
    }
    return Column(
      children: [
        for (var i = 0; i < rows.length; i++) ...[
          Row(
            children: [
              SizedBox(
                width: 20,
                child: Text(
                  '${i + 1}',
                  style: AppTextStyles.of(context).bodyMedium.copyWith(
                    color: AppColors.of(context).grey,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              Expanded(
                child: Text(
                  rows[i].title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppTextStyles.of(
                    context,
                  ).bodyMedium.copyWith(fontWeight: FontWeight.w600),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(
                ratingStyle
                    ? formatDecimal(rows[i].value)
                    : _compact(rows[i].value.toInt()),
                style: AppTextStyles.of(context).bodyMedium.copyWith(
                  fontWeight: FontWeight.w700,
                  color: AppColors.of(context).primary,
                ),
              ),
            ],
          ),
          if (i != rows.length - 1) const SizedBox(height: AppSpacing.sm),
        ],
      ],
    );
  }
}

class _RateRow extends StatelessWidget {
  const _RateRow({
    required this.label,
    required this.rate,
    required this.color,
  });

  final String label;
  final double rate;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                label,
                style: AppTextStyles.of(
                  context,
                ).bodyMedium.copyWith(fontWeight: FontWeight.w600),
              ),
            ),
            Text(
              '${(rate * 100).toStringAsFixed(0)}%',
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
            ),
          ],
        ),
        const SizedBox(height: 5),
        ClipRRect(
          borderRadius: BorderRadius.circular(999),
          child: LinearProgressIndicator(
            value: rate.clamp(0, 1),
            minHeight: 8,
            color: color,
            backgroundColor: AppColors.of(context).fieldBackground,
          ),
        ),
      ],
    );
  }
}
