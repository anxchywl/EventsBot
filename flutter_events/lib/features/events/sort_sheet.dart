part of 'events_screen.dart';

class _SortSheet extends StatefulWidget {
  const _SortSheet({required this.current, required this.onPick});
  final String current;
  final ValueChanged<String> onPick;

  @override
  State<_SortSheet> createState() => _SortSheetState();
}

class _SortSheetState extends State<_SortSheet> {
  late String _selected;

  @override
  void initState() {
    super.initState();
    _selected = widget.current;
  }

  @override
  Widget build(BuildContext context) {
    final textPrimary = AppColors.of(context).textPrimary;
    final divider = AppColors.of(context).borderGrey;

    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final group in _sortGroups) ...[
          for (int i = 0; i < group.options.length; i++) ...[
            _SortOption(
              label: group.options[i].label,
              value: group.options[i].value,
              selected: _selected == group.options[i].value,
              textColor: textPrimary,
              onTap: () {
                HapticFeedback.selectionClick();
                setState(() => _selected = group.options[i].value);
                widget.onPick(group.options[i].value);
                Navigator.of(context).pop();
              },
            ),
            if (i < group.options.length - 1)
              Divider(height: 1, indent: 20, endIndent: 20, color: divider),
          ],
        ],
        const SizedBox(height: 8),
      ],
    );
  }
}

class _SortOption extends StatefulWidget {
  const _SortOption({
    required this.label,
    required this.value,
    required this.selected,
    required this.textColor,
    required this.onTap,
  });
  final String label;
  final String value;
  final bool selected;
  final Color textColor;
  final VoidCallback onTap;

  @override
  State<_SortOption> createState() => _SortOptionState();
}

class _SortOptionState extends State<_SortOption> {
  bool _pressed = false;

  @override
  Widget build(BuildContext context) {
    final pressedColor = AppColors.of(
      context,
    ).primaryLight.withValues(alpha: 0.5);

    return GestureDetector(
      onTapDown: (_) => setState(() => _pressed = true),
      onTapUp: (_) {
        setState(() => _pressed = false);
        widget.onTap();
      },
      onTapCancel: () => setState(() => _pressed = false),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 80),
        color: _pressed ? pressedColor : AppColors.of(context).transparent,
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: AppSpacing.md,
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                widget.label,
                style: AppTextStyles.of(context).bodyLarge.copyWith(
                  fontWeight: widget.selected
                      ? FontWeight.w600
                      : FontWeight.w500,
                  color: widget.textColor,
                ),
              ),
            ),
            if (widget.selected)
              AppIcon(
                AppIcons.check,
                size: 18,
                color: AppColors.of(context).primary,
              ),
          ],
        ),
      ),
    );
  }
}
