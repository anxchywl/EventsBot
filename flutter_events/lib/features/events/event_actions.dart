import 'dart:async';

import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';
import 'event_favorite.dart';

class EventActions extends StatelessWidget {
  const EventActions({
    super.key,
    required this.favorite,
    required this.onRegister,
  });

  // null while the event cannot be kept
  final EventFavorite? favorite;

  // null without a page to register on
  final VoidCallback? onRegister;

  @override
  Widget build(BuildContext context) {
    final buttons = [
      if (favorite case final favorite?) _favoriteButton(context, favorite),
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

  Widget _favoriteButton(BuildContext context, EventFavorite favorite) {
    final strings = EventsL10n.current;
    final isKept = favorite.isKept;
    return FilledButton(
      onPressed: () => unawaited(favorite.toggle()),
      child: AnimatedSwitcher(
        duration: NumerMotion.of(context, NumerMotion.slow),
        child: Row(
          key: ValueKey(isKept),
          mainAxisSize: MainAxisSize.min,
          spacing: NumerSpace.sm,
          children: [
            if (isKept) const Icon(Icons.favorite_rounded, size: 18),
            Flexible(
              child: Text(
                isKept ? strings.inFavorites : strings.addToFavorites,
                textAlign: TextAlign.center,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
