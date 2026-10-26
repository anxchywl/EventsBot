import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

const _maxLength = 100;

List<EventModel> findEvents(
  List<EventModel> events, {
  required String text,
  required String? category,
}) {
  final wanted = text.trim().toLowerCase();
  return [
    for (final event in events)
      if ((category == null || event.category == category) &&
          (wanted.isEmpty ||
              '${event.title}\n${event.organizerName}\n${event.location}'
                  .toLowerCase()
                  .contains(wanted)))
        event,
  ];
}

class EventSearchField extends StatelessWidget {
  const EventSearchField({super.key, required this.controller});

  final TextEditingController controller;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsetsDirectional.only(end: NumerSpace.md),
    child: TextField(
      controller: controller,
      autofocus: true,
      maxLength: _maxLength,
      textInputAction: TextInputAction.search,
      style: context.text.heading.copyWith(fontWeight: FontWeight.w400),
      decoration: numerFieldDecoration(
        context,
        hint: EventsL10n.current.searchHint,
      ).copyWith(counterText: '', isDense: true),
    ),
  );
}

// null stands for all of them
class CategoryChooser extends StatelessWidget {
  const CategoryChooser({
    super.key,
    required this.categories,
    required this.selected,
    required this.onSelect,
  });

  final List<String> categories;
  final String? selected;
  final ValueChanged<String?> onSelect;

  @override
  Widget build(BuildContext context) => NumerSwipeRow(
    selected: selected == null ? 0 : categories.indexOf(selected!) + 1,
    side: NumerSpace.sm,
    children: [
      for (final category in [null, ...categories])
        NumerWordChoice(
          label: category ?? EventsL10n.current.all,
          isSelected: category == selected,
          onTap: () {
            HapticFeedback.selectionClick();
            onSelect(category);
          },
        ),
    ],
  );
}
