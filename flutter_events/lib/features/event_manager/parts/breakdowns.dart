part of '../event_manager_screen.dart';

class _CategoriesBody extends StatelessWidget {
  const _CategoriesBody({required this.rows});

  final List<AnalyticsCategory> rows;

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) {
      return _EmptyInsight(
        icon: Icons.category_outlined,
        text: EventsL10n.current.nothingYet,
      );
    }
    final maxCount = rows
        .map((r) => r.eventCount)
        .fold<int>(1, (a, b) => a > b ? a : b);
    final top = rows.take(3).toList();
    return Column(
      children: [
        for (var i = 0; i < top.length; i++) ...[
          _BreakdownRow(
            label: categoryTitle(top[i].category),
            value: top[i].eventCount,
            share: top[i].eventCount / maxCount,
            caption: _categoryCaption(top[i]),
            valueLabel: EventsL10n.current.eventCount(top[i].eventCount),
          ),
          if (i != top.length - 1) const SizedBox(height: AppSpacing.md),
        ],
        if (rows.length > 3)
          _ShowAllButton(
            onTap: () => showRankingSheet(
              context: context,
              title: EventsL10n.current.categories,
              // categories are already fully loaded — slice in memory
              loadPage: (offset, limit) async => rows
                  .skip(offset)
                  .take(limit)
                  .map(
                    (c) => RankRow(
                      label: categoryTitle(c.category),
                      value: '${c.eventCount}',
                      caption: _categoryCaption(c),
                    ),
                  )
                  .toList(),
            ),
          ),
      ],
    );
  }

  static String _categoryCaption(AnalyticsCategory c) =>
      '${EventsL10n.current.eventViews} ${_compact(c.views)}  ·  '
      '${EventsL10n.current.approvalShare(formatDecimal(c.approvalRate * 100, digits: 0))}'
      '${c.averageRating != null ? '  ·  ★ ${formatDecimal(c.averageRating!)}' : ''}';
}

class _OrganizersBody extends StatelessWidget {
  const _OrganizersBody({required this.rows, required this.filters});

  final List<AnalyticsOrganizer> rows;
  final AnalyticsFilters filters;

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) {
      return _EmptyInsight(
        icon: Icons.groups_outlined,
        text: EventsL10n.current.nothingYet,
      );
    }
    final maxCount = rows
        .map((r) => r.eventsCreated)
        .fold<int>(1, (a, b) => a > b ? a : b);
    final top = rows.take(3).toList();
    return Column(
      children: [
        for (var i = 0; i < top.length; i++) ...[
          _BreakdownRow(
            label: top[i].organizer,
            value: top[i].eventsCreated,
            share: top[i].eventsCreated / maxCount,
            caption: _organizerCaption(top[i]),
            valueLabel: EventsL10n.current.eventCount(top[i].eventsCreated),
          ),
          if (i != top.length - 1) const SizedBox(height: AppSpacing.md),
        ],
        if (rows.length >= 3)
          _ShowAllButton(
            onTap: () => showRankingSheet(
              context: context,
              title: EventsL10n.current.organizers,
              loadPage: (offset, limit) async {
                final page = await fetchAnalyticsOrganizers(
                  filters,
                  limit: limit,
                  offset: offset,
                );
                return page
                    .map(
                      (o) => RankRow(
                        label: o.organizer,
                        value: '${o.eventsCreated}',
                        caption: _organizerCaption(o),
                      ),
                    )
                    .toList();
              },
            ),
          ),
      ],
    );
  }

  static String _organizerCaption(AnalyticsOrganizer o) =>
      '${EventsL10n.current.eventViews} ${_compact(o.views)}  ·  '
      '${EventsL10n.current.approvalShare(formatDecimal(o.approvalRate * 100, digits: 0))}'
      '${o.averageRating != null ? '  ·  ★ ${formatDecimal(o.averageRating!)}' : ''}';
}

/// A labelled bar with a value and a small caption line — used for the
/// category/organizer breakdown rows.
class _BreakdownRow extends StatelessWidget {
  const _BreakdownRow({
    required this.label,
    required this.value,
    required this.share,
    required this.caption,
    this.valueLabel,
  });

  final String label;
  final int value;
  final double share;
  final String caption;

  /// Optional muted label shown after the number, e.g. "events".
  final String? valueLabel;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.of(
                  context,
                ).bodyMedium.copyWith(fontWeight: FontWeight.w600),
              ),
            ),
            Text(
              '$value',
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
            ),
            if (valueLabel != null) ...[
              const SizedBox(width: 3),
              Text(
                valueLabel!,
                style: AppTextStyles.of(
                  context,
                ).bodySmall.copyWith(color: AppColors.of(context).grey),
              ),
            ],
          ],
        ),
        const SizedBox(height: 5),
        ClipRRect(
          borderRadius: BorderRadius.circular(999),
          child: LinearProgressIndicator(
            value: share.clamp(0, 1),
            minHeight: 8,
            color: AppColors.of(context).primary,
            backgroundColor: AppColors.of(context).primaryLight,
          ),
        ),
        const SizedBox(height: 4),
        Text(
          caption,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: AppTextStyles.of(
            context,
          ).bodySmall.copyWith(color: AppColors.of(context).grey),
        ),
      ],
    );
  }
}

// ── Leaf widgets (reused across panels) ──────────────────────────────────────

/// "Show all" affordance that opens the full server-sorted list in a sheet.
class _ShowAllButton extends StatelessWidget {
  const _ShowAllButton({required this.onTap, this.label});

  final VoidCallback onTap;
  final String? label;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: AppTextButton(
        text: label ?? EventsL10n.current.showAll,
        onPressed: onTap,
      ),
    );
  }
}
