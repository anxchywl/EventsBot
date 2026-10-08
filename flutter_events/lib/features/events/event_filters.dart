part of 'events_screen.dart';

typedef _FilterRow = ({String title, String value, VoidCallback onTap});

class _EventFilters extends StatelessWidget {
  const _EventFilters({
    required this.searchController,
    required this.onSearchChanged,
    required this.rows,
    required this.onClearAll,
  });

  final TextEditingController searchController;
  final ValueChanged<String> onSearchChanged;
  final List<_FilterRow> rows;

  // null while every filter is at its default
  final VoidCallback? onClearAll;

  @override
  Widget build(BuildContext context) {
    final clearAll = onClearAll;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.df),
            child: _SearchField(
              controller: searchController,
              onChanged: onSearchChanged,
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          NumerBlock(
            children: [
              for (final row in rows)
                NumerRow(
                  title: row.title,
                  value: row.value,
                  showChevron: true,
                  onTap: row.onTap,
                ),
            ],
          ),
          if (clearAll != null)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
              child: Align(
                alignment: AlignmentDirectional.centerStart,
                child: AppTextButton(
                  text: EventsL10n.current.clearAll,
                  onPressed: clearAll,
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _SearchField extends StatelessWidget {
  const _SearchField({required this.controller, required this.onChanged});

  final TextEditingController controller;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: controller,
      builder: (context, value, _) => TextField(
        controller: controller,
        maxLength: 100,
        inputFormatters: [SanitizingFormatter()],
        textInputAction: TextInputAction.search,
        onChanged: onChanged,
        decoration: InputDecoration(
          labelText: EventsL10n.current.searchEvents,
          counterText: '',
          prefixIcon: const AppIcon(AppIcons.search),
          suffixIcon: value.text.isEmpty
              ? null
              : IconButton(
                  tooltip: EventsL10n.current.clearSearch,
                  icon: const AppIcon(AppIcons.close),
                  onPressed: () {
                    controller.clear();
                    onChanged('');
                  },
                ),
        ),
      ),
    );
  }
}

class _HostModeRow extends StatelessWidget {
  const _HostModeRow({required this.calendar, required this.onChanged});

  final bool calendar;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.df,
        AppSpacing.md,
        AppSpacing.df,
        0,
      ),
      child: SegmentedButton<bool>(
        showSelectedIcon: false,
        segments: [
          ButtonSegment(value: false, label: Text(EventsL10n.current.listView)),
          ButtonSegment(value: true, label: Text(EventsL10n.current.calendar)),
        ],
        selected: {calendar},
        onSelectionChanged: (selection) => onChanged(selection.single),
      ),
    );
  }
}
