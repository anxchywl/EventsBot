import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';

// a heart in the header that leaves only the favorites below
class FavoritesAction extends StatelessWidget {
  const FavoritesAction({
    super.key,
    required this.isOn,
    required this.onChanged,
  });

  final bool isOn;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => NumerIconAction(
    icon: AnimatedSwitcher(
      duration: NumerMotion.of(context, NumerMotion.base),
      child: Icon(
        isOn ? Icons.favorite_rounded : Icons.favorite_border_rounded,
        key: ValueKey(isOn),
        color: isOn ? Theme.of(context).colorScheme.primary : null,
      ),
    ),
    tooltip: EventsL10n.current.favorites,
    onPressed: () {
      HapticFeedback.selectionClick();
      onChanged(!isOn);
    },
  );
}
