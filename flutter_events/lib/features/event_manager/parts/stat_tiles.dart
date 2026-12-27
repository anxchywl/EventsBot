part of '../event_manager_screen.dart';

class _Stat {
  const _Stat(this.label, this.value, {this.span = 1});
  final String label;
  final String value;
  final int span;
}

class _StatGrid extends StatelessWidget {
  const _StatGrid({required this.stats});

  final List<_Stat> stats;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // mobile-first: 2 columns on phones, 3 on wider layouts
        final columns = constraints.maxWidth >= 520 ? 3 : 2;
        const spacing = AppSpacing.sm;
        final itemWidth =
            (constraints.maxWidth - spacing * (columns - 1)) / columns;
        return Wrap(
          spacing: spacing,
          runSpacing: spacing,
          children: [
            for (final stat in stats) ...[
              SizedBox(
                width:
                    itemWidth * stat.span.clamp(1, columns) +
                    spacing * (stat.span.clamp(1, columns) - 1),
                child: _StatTile(stat: stat),
              ),
            ],
          ],
        );
      },
    );
  }
}

class _StatTile extends StatelessWidget {
  const _StatTile({required this.stat});

  final _Stat stat;

  @override
  Widget build(BuildContext context) {
    final content = Container(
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
        crossAxisAlignment: CrossAxisAlignment.center,
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          _AnimatedValue(
            value: stat.value,
            style: AppTextStyles.of(
              context,
            ).bodyLarge.copyWith(fontWeight: FontWeight.w700),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 2),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Flexible(
                child: Text(
                  stat.label,
                  textAlign: TextAlign.center,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: AppTextStyles.of(
                    context,
                  ).bodySmall.copyWith(color: AppColors.of(context).grey),
                ),
              ),
            ],
          ),
        ],
      ),
    );
    return content;
  }
}

/// Fades between values when a metric changes (e.g. on filter switch), so
/// numbers update smoothly instead of snapping.
class _AnimatedValue extends StatelessWidget {
  const _AnimatedValue({
    required this.value,
    required this.style,
    this.textAlign,
  });

  final String value;
  final TextStyle style;
  final TextAlign? textAlign;

  @override
  Widget build(BuildContext context) {
    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 220),
      switchInCurve: Curves.easeOut,
      switchOutCurve: Curves.easeIn,
      transitionBuilder: (child, animation) =>
          FadeTransition(opacity: animation, child: child),
      child: Text(
        value,
        key: ValueKey(value),
        style: style,
        textAlign: textAlign,
      ),
    );
  }
}

class _InlineFact extends StatelessWidget {
  const _InlineFact({
    required this.label,
    required this.value,
    this.boldValue = true,
  });

  final String label;
  final String value;
  final bool boldValue;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: Text(
            label,
            style: AppTextStyles.of(
              context,
            ).bodyMedium.copyWith(color: AppColors.of(context).grey),
          ),
        ),
        Text(
          value,
          style: AppTextStyles.of(context).bodyMedium.copyWith(
            fontWeight: boldValue ? FontWeight.w700 : FontWeight.w400,
            color: AppColors.of(context).textPrimary,
          ),
        ),
      ],
    );
  }
}

class _MetricRow extends StatelessWidget {
  const _MetricRow({
    required this.label,
    required this.value,
    required this.color,
  });

  final String label;
  final int value;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(
          width: 9,
          height: 9,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
        const SizedBox(width: AppSpacing.sm),
        Expanded(
          child: Text(label, style: AppTextStyles.of(context).bodyMedium),
        ),
        Text(
          '$value',
          style: AppTextStyles.of(
            context,
          ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
        ),
      ],
    );
  }
}

class _BarInsight extends StatelessWidget {
  const _BarInsight({
    required this.label,
    required this.value,
    required this.share,
  });

  final String label;
  final int value;
  final double share;

  @override
  Widget build(BuildContext context) {
    return Column(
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
            Text('$value', style: AppTextStyles.of(context).bodyMedium),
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
      ],
    );
  }
}

class _EmptyInsight extends StatelessWidget {
  const _EmptyInsight({this.icon, required this.text});

  final IconData? icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.md),
      child: Center(
        child: Text(
          text,
          textAlign: TextAlign.center,
          style: AppTextStyles.of(
            context,
          ).bodyMedium.copyWith(color: AppColors.of(context).grey),
        ),
      ),
    );
  }
}
