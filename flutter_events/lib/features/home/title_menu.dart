import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';
import 'news_dot.dart';

const _unfold = Duration(milliseconds: 360);
const _fold = Duration(milliseconds: 260);
const double _rowHeight = 52;
const double _dim = 0.38;

// unfolds from the header over the dimmed page, null when nothing was picked
Future<int?> showTitleMenu(
  BuildContext context, {
  required double top,
  required List<String> labels,
  required int selected,
  Set<int> marked = const {},
}) => Navigator.of(context, rootNavigator: true).push(
  _TitleMenuRoute(
    top: top,
    labels: labels,
    selected: selected,
    marked: marked,
    label: MaterialLocalizations.of(context).modalBarrierDismissLabel,
    isStill: MediaQuery.disableAnimationsOf(context),
  ),
);

class _TitleMenuRoute extends PopupRoute<int> {
  _TitleMenuRoute({
    required this.top,
    required this.labels,
    required this.selected,
    required this.marked,
    required this.label,
    required this.isStill,
  });

  final double top;
  final List<String> labels;
  final int selected;

  // rows with something new behind them
  final Set<int> marked;
  final String label;
  final bool isStill;

  @override
  Color? get barrierColor => null;

  // covers the header too, so a tap on the title folds it again
  @override
  bool get barrierDismissible => true;

  @override
  String get barrierLabel => label;

  @override
  Duration get transitionDuration => isStill ? Duration.zero : _unfold;

  @override
  Duration get reverseTransitionDuration => isStill ? Duration.zero : _fold;

  @override
  Widget buildPage(
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
  ) {
    final colors = Theme.of(context).colorScheme;
    final shown = animation.drive(CurveTween(curve: NumerMotion.enter));
    return Padding(
      padding: EdgeInsets.only(top: top),
      child: Stack(
        children: [
          Positioned.fill(
            child: IgnorePointer(
              child: FadeTransition(
                opacity: shown,
                child: ColoredBox(color: colors.scrim.withValues(alpha: _dim)),
              ),
            ),
          ),
          ClipRRect(
            borderRadius: const BorderRadius.vertical(
              bottom: Radius.circular(NumerRadius.tile),
            ),
            child: Material(
              color: colors.surface,
              child: SizeTransition(
                sizeFactor: shown,
                axisAlignment: 1,
                child: FadeTransition(
                  opacity: shown,
                  child: _rows(context, colors),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _rows(BuildContext context, ColorScheme colors) => Padding(
    padding: const EdgeInsets.fromLTRB(
      NumerSpace.lg,
      0,
      NumerSpace.lg,
      NumerSpace.md,
    ),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (index, label) in labels.indexed)
          NumerPressable(
            selected: index == selected,
            semanticLabel: marked.contains(index)
                ? EventsL10n.current.hasNews(label)
                : null,
            onTap: () {
              if (!isCurrent) return;
              NumerFeedback.play(NumerTouch.pick);
              Navigator.pop(context, index);
            },
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: _rowHeight),
              child: Row(
                spacing: NumerSpace.sm,
                children: [
                  Flexible(
                    child: Text(
                      label,
                      style: context.text.heading.copyWith(
                        fontWeight: FontWeight.w500,
                        color: index == selected ? colors.primary : null,
                      ),
                    ),
                  ),
                  if (marked.contains(index)) const NewsDot(isShown: true),
                  if (index == selected) ...[
                    const Spacer(),
                    Icon(Icons.check_rounded, color: colors.primary),
                  ],
                ],
              ),
            ),
          ),
      ],
    ),
  );
}
