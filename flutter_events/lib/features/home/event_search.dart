import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

const eventSearchMaxLength = 100;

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
          label: category == null
              ? EventsL10n.current.all
              : categoryTitle(category),
          isSelected: category == selected,
          onTap: () {
            NumerFeedback.play(NumerTouch.pick);
            onSelect(category);
          },
        ),
    ],
  );
}
