import 'dart:async';

import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/campus_time.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import 'event_cover_box.dart';
import 'event_date_pane.dart';
import 'event_draft_keeper.dart';
import 'event_form.dart';
import 'event_form_steps.dart';

const _farewell = Duration(milliseconds: 2800);
const _longestAhead = 365;

// true once it was sent
Future<bool> showEventFormSheet(BuildContext context, {DateTime? day}) async {
  var isSent = false;
  await showNumerFormSheet<void>(
    context,
    builder: (_) => EventsStringsScope(
      child: EventFormSheet(day: day, onSent: () => isSent = true),
    ),
  );
  return isSent;
}

enum _Step { about, cover, when, date, start, end, extras, sent }

class EventFormSheet extends StatefulWidget {
  const EventFormSheet({
    super.key,
    this.editing,
    this.day,
    this.onSent,
    this.onBack,
  });

  final EventModel? editing;
  final DateTime? day;
  final VoidCallback? onSent;

  // from the first step, when another sheet turned into this one
  final VoidCallback? onBack;

  @override
  State<EventFormSheet> createState() => _EventFormSheetState();
}

class _EventFormSheetState extends State<EventFormSheet> {
  final _focus = NumerSheetFocusMode();
  late final _form = EventForm(editing: widget.editing, day: widget.day);
  late final _drafts = EventDraftKeeper(_form);
  Timer? _leaving;
  _Step _step = _Step.about;
  bool _isSending = false;
  bool _isRestored = false;
  String? _failure;

  @override
  void initState() {
    super.initState();
    unawaited(_restore());
    unawaited(_form.loadCategories());
    unawaited(_form.loadOthers());
  }

  @override
  void dispose() {
    _leaving?.cancel();
    _drafts.dispose();
    _form.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<void> _restore() async {
    final isRestored = await _drafts.restore();
    if (mounted && isRestored) setState(() => _isRestored = true);
  }

  void _go(_Step step) {
    _focus.release();
    if (step == _Step.start) _form.openStart();
    if (step == _Step.end) _form.openEnd();
    setState(() {
      _step = step;
      _failure = null;
    });
  }

  // null on the first step of a sheet of its own
  VoidCallback? get _back => switch (_step) {
    _Step.about => widget.onBack,
    _Step.cover || _Step.when => () => _go(_Step.about),
    _Step.date || _Step.start || _Step.end => () => _go(_Step.when),
    _Step.extras => () => _go(_Step.when),
    _Step.sent => null,
  };

  void _startOver() {
    _form.startOver();
    setState(() => _isRestored = false);
  }

  Future<void> _send() async {
    if (_isSending || _form.cover.isUploading) return;
    // the time may have passed since that step was left
    for (final (index, step) in const [_Step.about, _Step.when].indexed) {
      if (!_form.isReady(index)) return _go(step);
    }
    _focus.release();
    setState(() {
      _isSending = true;
      _failure = null;
    });
    String? failure;
    try {
      await _form.send();
    } on ApiException catch (error) {
      failure = error.message;
    } on Exception {
      failure = EventsL10n.current.somethingWentWrong;
    }
    if (failure == null) {
      _drafts.finish();
      widget.onSent?.call();
    }
    if (!mounted) return;
    setState(() {
      _isSending = false;
      _failure = failure;
      if (failure == null) _step = _Step.sent;
    });
    if (failure == null) _leaving = Timer(_farewell, _leave);
  }

  void _leave() {
    if (mounted && (ModalRoute.of(context)?.isCurrent ?? false)) {
      Navigator.of(context).pop();
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: _form,
    builder: (context, _) => NumerSheetStepsScope(
      onBack: _back,
      isBusy: _isSending,
      child: NumerSheetFrame(
        child: NumerStepMorph(
          child: KeyedSubtree(key: ValueKey(_step), child: _body()),
        ),
      ),
    ),
  );

  Widget _body() {
    final strings = EventsL10n.current;
    return switch (_step) {
      _Step.about => EventAboutStep(
        form: _form,
        focus: _focus,
        bar: _bar(
          widget.editing == null ? strings.newEvent : strings.editEvent,
          [
            if (_isRestored)
              NumerSheetBarAction(
                icon: Icons.delete_outline_rounded,
                tooltip: strings.startOver,
                isDestructive: true,
                onPressed: _startOver,
              ),
            _next(0, _Step.when),
          ],
        ),
        onCover: () => _go(_Step.cover),
      ),
      _Step.cover => EventCoverStep(
        cover: _form.cover,
        bar: _bar(strings.cover),
        onDone: _showAbout,
      ),
      _Step.when => EventWhenStep(
        form: _form,
        focus: _focus,
        bar: _bar(strings.whenAndWhere, [_next(1, _Step.extras)]),
        onDate: () => _go(_Step.date),
        onStart: () => _go(_Step.start),
        onEnd: () => _go(_Step.end),
      ),
      _Step.date => _dateStep(),
      _Step.start => _timeStep(
        strings.starts,
        _form.start ?? 0,
        _form.setStart,
      ),
      _Step.end => _timeStep(strings.ends, _form.end ?? 0, _form.setEnd),
      _Step.extras => EventExtrasStep(
        form: _form,
        focus: _focus,
        isEnabled: !_isSending,
        failure: _failure,
        bar: _bar(strings.ifNeeded, [
          NumerSheetBarAction(
            icon: Icons.check_rounded,
            tooltip: strings.sendRequest,
            isLoading: _isSending || _form.cover.isUploading,
            loadingHint: strings.loading,
            isShown: _form.isReady(2),
            onPressed: () => unawaited(_send()),
          ),
        ]),
      ),
      _Step.sent => const EventSentStep(),
    };
  }

  // only from there, the sheet may have moved on while the picture was chosen
  void _showAbout() {
    if (mounted && _step == _Step.cover) _go(_Step.about);
  }

  Widget _bar(String title, [List<NumerSheetBarAction> actions = const []]) =>
      Padding(
        padding: const EdgeInsets.only(bottom: NumerSpace.md),
        child: NumerSheetBar(
          title: title,
          hasBack: _back != null,
          onBack: _isSending ? null : _back,
          actions: actions,
        ),
      );

  NumerSheetBarAction _next(int step, _Step next) => NumerSheetBarAction(
    icon: Icons.arrow_forward_rounded,
    tooltip: EventsL10n.current.next,
    isShown: _form.isReady(step),
    onPressed: () => _go(next),
  );

  Widget _dateStep() {
    final today = campusToday();
    return _pane(
      EventsL10n.current.date,
      EventDatePane(
        picked: _form.day,
        first: today,
        last: dayAfter(today, _longestAhead),
        onPick: (day) {
          _form.pickDay(day);
          _go(_Step.when);
        },
      ),
    );
  }

  Widget _timeStep(String title, int minutes, ValueChanged<int> onChanged) =>
      _pane(
        title,
        Padding(
          padding: const EdgeInsets.symmetric(vertical: NumerSpace.lg),
          child: NumerTimeWheel(
            minutes: minutes,
            onChanged: onChanged,
            hoursLabel: EventsL10n.current.hours,
            minutesLabel: EventsL10n.current.minutes,
          ),
        ),
      );

  Widget _pane(String title, Widget child) => Column(
    mainAxisSize: MainAxisSize.min,
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [_bar(title), child],
  );
}
