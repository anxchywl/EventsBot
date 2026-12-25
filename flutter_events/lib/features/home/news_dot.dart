import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

const double _side = 7;

// something has changed behind the name it stands beside
class NewsDot extends StatelessWidget {
  const NewsDot({super.key, required this.isShown});

  final bool isShown;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: AnimatedScale(
      scale: isShown ? 1 : 0,
      duration: NumerMotion.of(context, NumerMotion.slow),
      curve: NumerMotion.enter,
      child: SizedBox.square(
        dimension: _side,
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.primary,
            shape: BoxShape.circle,
          ),
        ),
      ),
    ),
  );
}
