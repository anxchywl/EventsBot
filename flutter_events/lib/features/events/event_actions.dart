import 'dart:async';

import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';
import 'event_going.dart';

class EventActions extends StatelessWidget {
  const EventActions({
    super.key,
    required this.going,
    required this.onRegister,
  });

  // null once the event has started
  final EventGoing? going;

  // null without a page to register on
  final VoidCallback? onRegister;

  @override
  Widget build(BuildContext context) {
    final buttons = [
      if (going case final going?) _goingButton(context, going),
      if (onRegister case final onRegister?)
        FilledButton(
          onPressed: onRegister,
          child: Text(EventsL10n.current.register),
        ),
    ];
    if (buttons.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: NumerSpace.xl),
      child: Row(
        spacing: NumerSpace.sm,
        children: [for (final button in buttons) Expanded(child: button)],
      ),
    );
  }

  // filled with the accent once the answer is yes
  Widget _goingButton(BuildContext context, EventGoing going) {
    final strings = EventsL10n.current;
    final scheme = Theme.of(context).colorScheme;
    final isGoing = going.isGoing;
    return Semantics(
      selected: isGoing,
      child: FilledButton(
        style: isGoing ? NumerTheme.chosen(scheme) : null,
        onPressed: () => unawaited(going.toggle()),
        child: AnimatedSwitcher(
          duration: NumerMotion.of(context, NumerMotion.slow),
          child: Text(
            isGoing ? strings.going : strings.goToEvent,
            key: ValueKey(isGoing),
            textAlign: TextAlign.center,
          ),
        ),
      ),
    );
  }
}
