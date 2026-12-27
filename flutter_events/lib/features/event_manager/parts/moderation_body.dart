part of '../event_manager_screen.dart';

class _ModerationBody extends StatelessWidget {
  const _ModerationBody({required this.data, this.eventPinned = false});

  final AnalyticsModeration data;
  final bool eventPinned;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _RateRow(
          label: EventsL10n.current.approvalRate,
          rate: data.approvalRate,
          color: AppColors.of(context).success,
        ),
        const SizedBox(height: AppSpacing.sm),
        _RateRow(
          label: EventsL10n.current.rejectionRate,
          rate: data.rejectionRate,
          color: AppColors.of(context).error,
        ),
        const SizedBox(height: AppSpacing.sm),
        _RateRow(
          label: EventsL10n.current.needsChangesRate,
          rate: data.needsChangesRate,
          color: AppColors.of(context).orange,
        ),
        const SizedBox(height: AppSpacing.lg),
        _StatGrid(
          stats: [
            // queue size is portfolio-wide for all events only
            if (!eventPinned)
              _Stat(EventsL10n.current.queueSize, '${data.queueSize}'),
            _Stat(
              EventsL10n.current.avgIterations,
              switch (data.avgReviewIterations) {
                final value? => formatDecimal(value),
                null => '—',
              },
            ),
            _Stat(
              EventsL10n.current.timeToFirstDecision,
              _humanDuration(data.avgTimeToFirstDecisionSeconds),
            ),
            _Stat(
              EventsL10n.current.avgReviewTime,
              _humanDuration(data.avgTotalReviewSeconds),
            ),
          ],
        ),
        // longest pending is redundant for a pinned event
        // threshold buckets are not useful for a pinned event
        // longest pending and threshold buckets removed per user request
      ],
    );
  }
}

/// Per-event moderation detail — shown instead of _ModerationBody when a
/// single event is pinned. Renders the full chronological history log plus
/// exact timing/iteration counters. No rates, no averages, no tooltips.
class _EventModerationDetailBody extends StatelessWidget {
  const _EventModerationDetailBody({required this.data});

  final EventModerationDetail data;

  @override
  Widget build(BuildContext context) {
    final history = data.history;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // ── Quick-glance counters ─────────────────────────────────────────
        _StatGrid(
          stats: [
            _Stat(
              EventsL10n.current.totalReviewTime,
              _humanDuration(data.totalReviewSeconds),
            ),
            _Stat(
              EventsL10n.current.reviewIterations,
              '${data.reviewIterations}',
            ),
            _Stat(
              EventsL10n.current.needsChangesCount,
              '${data.needsChangesCount}',
            ),
            _Stat(
              EventsL10n.current.resubmissionCount,
              '${data.resubmissionCount}',
            ),
          ],
        ),

        // ── Full history timeline ─────────────────────────────────────────
        if (history.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.lg),
          Text(
            EventsL10n.current.moderationTimeline,
            style: AppTextStyles.of(
              context,
            ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: AppSpacing.md),
          for (var i = 0; i < history.length; i++)
            _ModerationTimelineEntry(
              entry: history[i],
              isLast: i == history.length - 1,
            ),
        ],
      ],
    );
  }
}

class _ModerationTimelineEntry extends StatelessWidget {
  const _ModerationTimelineEntry({required this.entry, required this.isLast});

  final ModerationLogEntry entry;
  final bool isLast;

  static const _dotSize = 10.0;
  static const _lineWidth = 2.0;

  @override
  Widget build(BuildContext context) {
    final color = _actionColor(context, entry.action);
    final label = _localizeAction(entry.action);

    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // ── Connector column (dot + vertical line) ─────────────────────
          SizedBox(
            width: 24,
            child: Column(
              children: [
                // Offset pushes the dot to the vertical centre of the label
                // text line (bodyMedium ~18 px tall → (18 − 10) / 2 = 4 px).
                const SizedBox(height: 4),
                Container(
                  width: _dotSize,
                  height: _dotSize,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                  ),
                ),
                if (!isLast)
                  Expanded(
                    child: Center(
                      child: Container(
                        width: _lineWidth,
                        color: AppColors.of(context).lightGrey,
                      ),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          // ── Entry card ─────────────────────────────────────────────────
          Expanded(
            child: Padding(
              padding: EdgeInsets.only(bottom: isLast ? 0 : AppSpacing.md),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Action label + timestamp
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          label,
                          style: AppTextStyles.of(context).bodyMedium.copyWith(
                            color: color,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      Text(
                        _fmtDatetime(entry.createdAt),
                        style: AppTextStyles.of(
                          context,
                        ).bodySmall.copyWith(color: AppColors.of(context).grey),
                      ),
                    ],
                  ),
                  // Actor name
                  if (entry.actorName != null) ...[
                    const SizedBox(height: 2),
                    Text(
                      entry.actorName!,
                      style: AppTextStyles.of(
                        context,
                      ).bodySmall.copyWith(color: AppColors.of(context).grey),
                    ),
                  ],
                  // Comment bubble
                  if (entry.comment != null && entry.comment!.isNotEmpty) ...[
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
                        entry.comment!,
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
    switch (action) {
      case 'approved':
      case 'restored':
        return AppColors.of(context).success;
      case 'rejected':
        return AppColors.of(context).error;
      case 'needs_changes':
        return AppColors.of(context).orange;
      case 'submitted':
      case 'resubmitted':
        return AppColors.of(context).primary;
      case 'cancelled':
        return AppColors.of(context).error;
      case 'archived':
      case 'edited':
        return AppColors.of(context).grey;
      default:
        return AppColors.of(context).grey;
    }
  }

  static String _localizeAction(String action) {
    switch (action) {
      case 'approved':
        return EventsL10n.current.approvedLabel;
      case 'rejected':
        return EventsL10n.current.rejectedLabel;
      case 'needs_changes':
        return EventsL10n.current.needsChangesLabel;
      case 'pending':
        return EventsL10n.current.pendingLabel;
      case 'submitted':
        return EventsL10n.current.submittedAction;
      case 'resubmitted':
        return EventsL10n.current.resubmitted;
      case 'cancelled':
        return EventsL10n.current.cancelledLabel;
      case 'archived':
        return EventsL10n.current.archivedLabel;
      case 'restored':
        return EventsL10n.current.restoredAction;
      case 'edited':
        return EventsL10n.current.editedAction;
      default:
        return action;
    }
  }

  static String _fmtDatetime(String value) {
    final date = DateTime.tryParse(value)?.toLocal();
    return date == null ? value : formatDateTime(date);
  }
}

// ── Reviews bottom sheet ─────────────────────────────────────────────────────

const _waitingReviews = 4;
