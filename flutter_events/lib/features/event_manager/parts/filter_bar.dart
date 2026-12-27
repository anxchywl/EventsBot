part of '../event_manager_screen.dart';

class _FilterBar extends StatelessWidget {
  const _FilterBar({
    required this.period,
    required this.selectedEvent,
    required this.categoryName,
    required this.organizer,
    required this.onPickPeriod,
    required this.onPickEvent,
    required this.onClearEvent,
    required this.onPickCategory,
    required this.onPickOrganizer,
  });

  final AnalyticsPeriod period;
  final AnalyticsEventOption? selectedEvent;
  final String? categoryName;
  final String? organizer;
  final VoidCallback onPickPeriod;
  final VoidCallback onPickEvent;
  final VoidCallback onClearEvent;
  final VoidCallback onPickCategory;
  final VoidCallback onPickOrganizer;

  @override
  Widget build(BuildContext context) {
    // When an event is pinned it is the sole active filter: show just its pill
    // (with clear). The period/category/organizer selections are preserved in
    // state and reappear when the event filter is cleared.
    if (selectedEvent != null) {
      return _FilterPill(
        label: selectedEvent!.title,
        highlighted: true,
        onTap: onPickEvent,
        trailing: IconButton(
          tooltip: EventsL10n.current.allEvents,
          onPressed: onClearEvent,
          icon: Icon(
            Icons.close,
            size: 18,
            color: AppColors.of(context).primary,
          ),
        ),
      );
    }

    // Single horizontal scroll row of compact chips: sizing to content instead
    // of forcing every filter into an equal-width 2-column grid keeps short
    // labels (e.g. "All Events") from wasting half the row.
    return SizedBox(
      height: 36,
      child: ListView(
        scrollDirection: Axis.horizontal,
        physics: const ClampingScrollPhysics(),
        children: [
          _FilterPill(
            icon: Icons.calendar_today_outlined,
            label: period.type == PeriodType.custom
                ? EventsL10n.current.custom
                : period.label,
            highlighted: period.type == PeriodType.custom,
            onTap: onPickPeriod,
            compact: true,
          ),
          const SizedBox(width: AppSpacing.sm),
          _FilterPill(
            icon: Icons.event_note_outlined,
            label: EventsL10n.current.allEvents,
            onTap: onPickEvent,
            compact: true,
          ),
          const SizedBox(width: AppSpacing.sm),
          _FilterPill(
            icon: Icons.category_outlined,
            label: categoryName == null
                ? EventsL10n.current.allCategories
                : categoryTitle(categoryName!),
            highlighted: categoryName != null,
            onTap: onPickCategory,
            compact: true,
          ),
          const SizedBox(width: AppSpacing.sm),
          _FilterPill(
            icon: Icons.groups_outlined,
            label: organizer ?? EventsL10n.current.allOrganizers,
            highlighted: organizer != null,
            onTap: onPickOrganizer,
            compact: true,
          ),
        ],
      ),
    );
  }
}

class _FilterPill extends StatelessWidget {
  const _FilterPill({
    this.icon,
    required this.label,
    this.trailing,
    this.onTap,
    this.highlighted = false,
    this.compact = false,
  });

  final IconData? icon;
  final String label;
  final Widget? trailing;
  final VoidCallback? onTap;
  final bool highlighted;
  // Sizes the chip to its content (capped) instead of filling the parent's
  // width — used in the horizontally-scrolling filter row so short labels
  // ("All Events") don't stretch as wide as long ones (an organizer name).
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final fg = highlighted
        ? AppColors.of(context).primary
        : AppColors.of(context).textPrimary;
    final labelText = Text(
      label,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style:
          (compact
                  ? AppTextStyles.of(context).bodySmall
                  : AppTextStyles.of(context).bodyMedium)
              .copyWith(color: fg, fontWeight: FontWeight.w700),
    );
    final radius = compact
        ? AppSpacing.borderRadiusLg
        : AppSpacing.borderRadiusMd;
    return Material(
      color: highlighted
          ? AppColors.of(context).primaryLight
          : AppColors.of(context).surface,
      borderRadius: radius,
      child: InkWell(
        onTap: onTap,
        borderRadius: radius,
        child: Container(
          height: compact ? 36 : null,
          padding: EdgeInsets.symmetric(
            horizontal: AppSpacing.md,
            vertical: compact ? 0 : AppSpacing.sm + 2,
          ),
          child: Row(
            mainAxisSize: compact ? MainAxisSize.min : MainAxisSize.max,
            children: [
              if (icon != null) ...[
                Icon(icon, size: compact ? 14 : 16, color: fg),
                const SizedBox(width: AppSpacing.sm),
              ],
              compact
                  ? ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 140),
                      child: labelText,
                    )
                  : Expanded(child: labelText),
              if (trailing != null) ...[const SizedBox(width: 4), trailing!],
            ],
          ),
        ),
      ),
    );
  }
}

// ── Generic independently-failable panel ─────────────────────────────────────
