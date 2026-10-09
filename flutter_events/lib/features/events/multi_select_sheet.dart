part of 'events_screen.dart';

const String _searchFieldId = 'search';

class _MultiSelectSheet extends StatefulWidget {
  const _MultiSelectSheet({
    required this.title,
    required this.options,
    required this.selected,
    required this.withSearch,
    required this.onChanged,
  });
  final String title;
  final List<String> options;
  final Set<String> selected;
  final bool withSearch;
  final ValueChanged<Set<String>> onChanged;

  @override
  State<_MultiSelectSheet> createState() => _MultiSelectSheetState();
}

class _MultiSelectSheetState extends State<_MultiSelectSheet> {
  late Set<String> _selected;
  String _query = '';
  late final NumerSheetFocusMode _focus;

  @override
  void initState() {
    super.initState();
    _selected = Set.from(widget.selected);
    _focus = NumerSheetFocusMode();
  }

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  void _toggle(String value) {
    HapticFeedback.selectionClick();
    setState(() {
      if (_selected.contains(value)) {
        _selected.remove(value);
      } else {
        _selected.add(value);
      }
    });
    widget.onChanged(Set.from(_selected));
  }

  @override
  Widget build(BuildContext context) {
    final mq = MediaQuery.of(context);
    final keyboard = mq.viewInsets.bottom;
    return ConstrainedBox(
      constraints: BoxConstraints(
        maxHeight: (mq.size.height - keyboard) * 0.7 + keyboard,
      ),
      child: NumerSheetBody(
        title: widget.title,
        focusMode: _focus,
        doneLabel: EventsL10n.current.done,
        builder: _buildContent,
      ),
    );
  }

  Widget _buildContent(BuildContext context) {
    final filtered = _query.isEmpty
        ? widget.options
        : widget.options
              .where((o) => o.toLowerCase().contains(_query))
              .toList();

    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (widget.withSearch) ...[
          TextField(
            focusNode: _focus.nodeFor(_searchFieldId),
            maxLength: 50,
            inputFormatters: [SanitizingFormatter()],
            textInputAction: TextInputAction.done,
            onSubmitted: (_) => _focus.release(),
            onChanged: (v) =>
                setState(() => _query = _sanitizeSearchInput(v).toLowerCase()),
            decoration: InputDecoration(
              labelText: EventsL10n.current.search,
              counterText: '',
              prefixIcon: const AppIcon(AppIcons.search),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
        ],
        // the matches stay while typing, they are what the field is for
        for (final option in filtered)
          ListTile(
            contentPadding: EdgeInsets.zero,
            selected: _selected.contains(option),
            title: Text(option),
            trailing: _selected.contains(option)
                ? const AppIcon(AppIcons.check)
                : null,
            onTap: () => _toggle(option),
          ),
        if (filtered.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.df),
            child: Text(
              EventsL10n.current.nothingFound,
              textAlign: TextAlign.center,
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(color: AppColors.of(context).grey),
            ),
          ),
      ],
    );
  }
}
