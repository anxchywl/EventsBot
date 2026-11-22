import 'package:flutter/material.dart';
import 'package:numer_ui/compat.dart';

const _cards = 5;
const _cover = 76.0;

// a date and the requests under it
class RequestListSkeleton extends StatelessWidget {
  const RequestListSkeleton({super.key});

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    physics: const NeverScrollableScrollPhysics(),
    padding: const EdgeInsets.symmetric(horizontal: NumerSpace.lg),
    child: NumerSkeletonShape(
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(vertical: NumerSpace.sm + 4),
            child: NumerSkeletonLine(
              Theme.of(context).textTheme.titleMedium,
              share: 0.4,
            ),
          ),
          for (var card = 0; card < _cards; card++)
            Padding(
              padding: const EdgeInsets.only(bottom: NumerSpace.sm),
              child: _card(context),
            ),
        ],
      ),
    ),
  );

  Widget _card(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return AppCard(
      padding: const EdgeInsets.all(NumerSpace.md),
      child: Row(
        children: [
          const NumerSkeletonBox(width: _cover, height: _cover),
          const SizedBox(width: NumerSpace.md),
          Expanded(
            child: Column(
              children: [
                NumerSkeletonLine(text.titleSmall, share: 0.7),
                const SizedBox(height: 3),
                NumerSkeletonLine(text.bodySmall, share: 0.5),
                NumerSkeletonLine(text.bodySmall, share: 0.4),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
