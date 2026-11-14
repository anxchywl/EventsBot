import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';

// leaves only the events the person goes to
class GoingAction extends StatelessWidget {
  const GoingAction({super.key, required this.isOn, required this.onChanged});

  final bool isOn;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => NumerIconAction(
    icon: AnimatedSwitcher(
      duration: NumerMotion.of(context, NumerMotion.base),
      child: Icon(
        isOn ? Icons.event_available_rounded : Icons.event_available_outlined,
        key: ValueKey(isOn),
        color: isOn ? Theme.of(context).colorScheme.primary : null,
      ),
    ),
    tooltip: EventsL10n.current.going,
    onPressed: () {
      HapticFeedback.selectionClick();
      onChanged(!isOn);
    },
  );
}
