import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../shared/sheet_problem.dart';
import 'event_cover_box.dart';
import 'event_form.dart';
import 'event_form_validation.dart';

const _aboutLines = 3;
const _noteLines = 2;

class EventAboutStep extends StatelessWidget {
  const EventAboutStep({
    super.key,
    required this.form,
    required this.focus,
    required this.bar,
    required this.onCover,
  });

  final EventForm form;
  final NumerSheetFocusMode focus;
  final Widget bar;
  final VoidCallback onCover;

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return _FormStep(
      focus: focus,
      bar: bar,
      problem: form.problem(0),
      children: (step) => [
        step.chrome(EventCoverBox(cover: form.cover, onTap: onCover)),
        step.gap(),
        step.field(
          form,
          EventField.title,
          hint: strings.name,
          limit: EventFormLimits.title,
          next: EventField.organizer,
        ),
        step.gap(),
        step.field(
          form,
          EventField.organizer,
          hint: strings.organizerHint,
          limit: EventFormLimits.organizer,
          next: EventField.about,
        ),
        step.gap(),
        step.field(
          form,
          EventField.about,
          hint: strings.about,
          limit: EventFormLimits.description,
          lines: _aboutLines,
        ),
        step.chrome(
          Padding(
            padding: const EdgeInsets.only(top: NumerSpace.sm),
            child: _categories(context, strings),
          ),
        ),
      ],
    );
  }

  Widget _categories(BuildContext context, EventsStrings strings) {
    final categories = form.categories;
    if (categories == null) {
      return SizedBox(
        height: 48,
        child: Center(
          child: form.hasCategoryFailure
              ? TextButton(
                  onPressed: form.loadCategories,
                  child: Text(strings.retry),
                )
              : NumerButtonChild(
                  label: '',
                  loading: true,
                  loadingHint: strings.loading,
                ),
        ),
      );
    }
    return NumerSwipeRow(
      selected: categories.indexWhere(
        (category) => category.name == form.category,
      ),
      children: [
        for (final category in categories)
          NumerWordChoice(
            label: categoryTitle(category.name),
            isSelected: category.name == form.category,
            onTap: () {
              NumerFeedback.play(NumerTouch.pick);
              form.pickCategory(category.name);
            },
          ),
      ],
    );
  }
}

class EventWhenStep extends StatelessWidget {
  const EventWhenStep({
    super.key,
    required this.form,
    required this.focus,
    required this.bar,
    required this.onDate,
    required this.onStart,
    required this.onEnd,
  });

  final EventForm form;
  final NumerSheetFocusMode focus;
  final Widget bar;
  final VoidCallback onDate;
  final VoidCallback onStart;
  final VoidCallback onEnd;

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return _FormStep(
      focus: focus,
      bar: bar,
      problem: form.problem(1),
      children: (step) => [
        step.chrome(
          Column(
            children: [
              NumerValueRow(
                title: strings.date,
                value: _dayValue(form.day),
                onTap: onDate,
              ),
              NumerValueRow(
                title: strings.starts,
                value: _timeValue(form.start),
                onTap: onStart,
              ),
              NumerValueRow(
                title: strings.ends,
                value: form.isOvernight
                    ? strings.nextDay(_timeValue(form.end))
                    : _timeValue(form.end),
                onTap: onEnd,
              ),
              const SizedBox(height: NumerSpace.sm),
            ],
          ),
        ),
        step.field(
          form,
          EventField.place,
          hint: strings.place,
          limit: EventFormLimits.location,
        ),
      ],
    );
  }
}

class EventExtrasStep extends StatelessWidget {
  const EventExtrasStep({
    super.key,
    required this.form,
    required this.focus,
    required this.bar,
    required this.isEnabled,
    required this.failure,
  });

  final EventForm form;
  final NumerSheetFocusMode focus;
  final Widget bar;
  final bool isEnabled;
  final String? failure;

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return _FormStep(
      focus: focus,
      bar: bar,
      problem: form.problem(2) ?? failure,
      isEnabled: isEnabled,
      children: (step) => [
        step.field(
          form,
          EventField.link,
          hint: strings.registrationLink,
          limit: EventFormLimits.registrationUrl,
          next: EventField.kit,
          isLink: true,
        ),
        step.gap(),
        step.field(
          form,
          EventField.kit,
          hint: strings.itEquipment,
          limit: EventFormLimits.resource,
          lines: _noteLines,
        ),
        step.gap(),
        step.field(
          form,
          EventField.materials,
          hint: strings.materials,
          limit: EventFormLimits.resource,
          lines: _noteLines,
        ),
      ],
    );
  }
}

class EventSentStep extends StatelessWidget {
  const EventSentStep({super.key});

  @override
  Widget build(BuildContext context) {
    final strings = EventsL10n.current;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: NumerSpace.lg,
      children: [
        NumerSheetBar(title: strings.sent, hasBack: false),
        const NumerDrawnCheck(),
        Semantics(
          liveRegion: true,
          child: Text(
            strings.moderationTimeframe,
            textAlign: TextAlign.center,
            style: context.text.item.copyWith(fontWeight: FontWeight.w400),
          ),
        ),
        const SizedBox.shrink(),
      ],
    );
  }
}

// one step with fields, what is wrong stands under them
class _FormStep extends StatelessWidget {
  const _FormStep({
    required this.focus,
    required this.bar,
    required this.problem,
    required this.children,
    this.isEnabled = true,
  });

  final NumerSheetFocusMode focus;
  final Widget bar;
  final String? problem;
  final List<Widget> Function(_FormStep step) children;
  final bool isEnabled;

  @override
  Widget build(BuildContext context) => NumerFocusForm(
    focus: focus,
    doneLabel: EventsL10n.current.done,
    bar: bar,
    builder: (context) => IgnorePointer(
      ignoring: !isEnabled,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ...children(this),
          if (problem case final problem?) chrome(SheetProblem(problem)),
        ],
      ),
    ),
  );

  // the sheet around it animates the height
  Widget chrome(Widget child) => NumerFocusFold(
    hidden: focus.hidesChrome,
    animateSize: false,
    child: child,
  );

  Widget gap() => NumerFocusGap(
    hidden: focus.hidesChrome,
    height: NumerSpace.md,
    animateSize: false,
  );

  Widget field(
    EventForm form,
    EventField field, {
    required String hint,
    required int limit,
    int lines = 1,
    EventField? next,
    bool isLink = false,
  }) => NumerFocusFold(
    hidden: focus.hides(field),
    animateSize: false,
    child: NumerFormField(
      hint: hint,
      controller: form.texts[field]!,
      focusNode: focus.nodeFor(field),
      onSubmitted: next == null ? null : () => focus.moveTo(next),
      enabled: isEnabled,
      isOnSheet: true,
      maxLength: limit,
      maxLines: lines,
      keyboardType: isLink ? TextInputType.url : null,
      capitalization: isLink
          ? TextCapitalization.none
          : TextCapitalization.sentences,
      formatters: [
        if (lines == 1) FilteringTextInputFormatter.singleLineFormatter,
      ],
    ),
  );
}

String _dayValue(DateTime? day) =>
    day == null ? EventsL10n.current.choose : mediumDay(day);

String _timeValue(int? minutes) =>
    minutes == null ? EventsL10n.current.choose : clockOf(minutes);
