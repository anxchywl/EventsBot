import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_strings.dart';
import '../shared/event_cover_image.dart';
import '../shared/sheet_problem.dart';
import 'event_cover.dart';

const double _coverHeight = 112;
const double _shownCoverHeight = 176;

class EventCoverBox extends StatelessWidget {
  const EventCoverBox({super.key, required this.cover, required this.onTap});

  final EventCover cover;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final strings = EventsL10n.current;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        NumerPressable(
          style: NumerPressStyle.tile,
          semanticLabel: strings.cover,
          onTap: onTap,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(NumerRadius.tile),
            child: ColoredBox(
              color: scheme.surface,
              child: SizedBox(
                height: cover.isEmpty ? _coverHeight : _shownCoverHeight,
                child: cover.isEmpty ? _empty(context, strings) : _picture(),
              ),
            ),
          ),
        ),
        if (cover.error case final error?) SheetProblem(error),
      ],
    );
  }

  Widget _empty(BuildContext context, EventsStrings strings) => Column(
    mainAxisAlignment: MainAxisAlignment.center,
    spacing: NumerSpace.xs,
    children: [
      Icon(
        Icons.photo_camera_outlined,
        color: Theme.of(context).colorScheme.onSurfaceVariant,
      ),
      Text(strings.cover, style: context.text.label),
    ],
  );

  Widget _picture() => Stack(
    fit: StackFit.expand,
    children: [
      AnimatedOpacity(
        opacity: cover.isUploading ? 0.4 : 1,
        duration: NumerMotion.slow,
        child: switch (cover.bytes) {
          null => EventCoverImage(url: cover.shownUrl),
          final bytes => Image.memory(
            bytes,
            fit: BoxFit.cover,
            gaplessPlayback: true,
          ),
        },
      ),
      if (cover.isUploading)
        Center(
          child: NumerButtonChild(
            label: '',
            loading: true,
            loadingHint: EventsL10n.current.uploading,
          ),
        ),
    ],
  );
}

class EventCoverStep extends StatelessWidget {
  const EventCoverStep({
    super.key,
    required this.cover,
    required this.bar,
    required this.onDone,
  });

  final EventCover cover;
  final Widget bar;
  final VoidCallback onDone;

  Future<void> _pick(ImageSource source) async {
    final picking = cover.pick(source);
    onDone();
    await picking;
  }

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        bar,
        if (cover.hasFailed)
          _choice(context, strings.retry, () {
            cover.upload();
            onDone();
          }),
        _choice(context, strings.gallery, () => _pick(ImageSource.gallery)),
        _choice(context, strings.camera, () => _pick(ImageSource.camera)),
        if (!cover.isEmpty)
          _choice(context, strings.remove, () {
            cover.remove();
            onDone();
          }, isDestructive: true),
      ],
    );
  }

  Widget _choice(
    BuildContext context,
    String label,
    VoidCallback onTap, {
    bool isDestructive = false,
  }) => NumerPressable(
    onTap: onTap,
    child: ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 52),
      child: Center(
        child: Text(
          label,
          style: context.text.heading.copyWith(
            fontWeight: FontWeight.w500,
            color: isDestructive ? Theme.of(context).colorScheme.error : null,
          ),
        ),
      ),
    ),
  );
}
