import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

class SheetProblem extends StatelessWidget {
  const SheetProblem(this.text, {super.key});

  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: NumerSpace.md),
    child: Semantics(
      liveRegion: true,
      child: Text(
        text,
        textAlign: TextAlign.center,
        style: context.text.label.copyWith(
          color: Theme.of(context).colorScheme.error,
        ),
      ),
    ),
  );
}
