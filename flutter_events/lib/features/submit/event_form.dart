import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/campus_time.dart';
import '../../core/event_draft_store.dart';
import '../../core/exceptions.dart';
import '../../core/refusals.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/category_model.dart';
import '../../models/event_model.dart';
import 'event_cover.dart';
import 'event_form_validation.dart';

const _usualLength = 60;
const _dayLength = 24 * 60;

enum EventField { title, organizer, about, place, link, kit, materials }

// what a new or an edited event says until it is sent
class EventForm extends ChangeNotifier {
  EventForm({this.editing, DateTime? day})
    : cover = EventCover(savedUrl: editing?.coverUrl) {
    _reset(day);
    _initial = _snapshot();
    for (final text in texts.values) {
      text.addListener(notifyListeners);
    }
    cover.addListener(notifyListeners);
  }

  final EventModel? editing;
  final EventCover cover;
  final Map<EventField, TextEditingController> texts = {
    for (final field in EventField.values) field: TextEditingController(),
  };
  late final String _initial;
  late String _requestId;
  DateTime? _day;
  int? _start;
  int? _end;
  int? _endBefore;
  String? _category;
  List<CategoryModel>? _categories;
  bool _hasCategoryFailure = false;
  List<EventModel> _others = const [];
  bool _isDisposed = false;

  DateTime? get day => _day;
  int? get start => _start;
  int? get end => _end;
  String? get category => _category;
  List<CategoryModel>? get categories => _categories;
  bool get hasCategoryFailure => _hasCategoryFailure;
  bool get isChanged => _snapshot() != _initial || cover.isChanged;

  int? get _categoryId => _categories
      ?.where((category) => category.name == _category)
      .firstOrNull
      ?.id;

  String _text(EventField field) => texts[field]!.text;

  void _reset(DateTime? day) {
    final event = editing;
    _requestId = createEventRequestId();
    for (final field in EventField.values) {
      texts[field]!.text = event == null
          ? (field == EventField.organizer ? AuthStore.firstName ?? '' : '')
          : _saved(event, field);
    }
    _day = event == null ? day : eventDay(event);
    _start = minutesOfDay(event?.eventTime);
    _end = minutesOfDay(event?.eventEndTime);
    _category = event?.category;
  }

  static String _saved(EventModel event, EventField field) => switch (field) {
    EventField.title => event.title,
    EventField.organizer => event.organizerName,
    EventField.about => event.description,
    EventField.place => event.location,
    EventField.link => event.registrationUrl ?? '',
    EventField.kit => event.itEquipment ?? '',
    EventField.materials => event.materials ?? '',
  };

  void startOver() {
    _reset(null);
    cover.reset();
    _notify();
  }

  void pickDay(DateTime day) {
    _day = day;
    _notify();
  }

  void pickCategory(String category) {
    _category = category;
    _notify();
  }

  // the wheel passes many times on its way, the end waits for the last one
  void openStart() {
    _endBefore = _end;
    if (_start == null) {
      final now = campusNow();
      final time = suggestEventStartTime(date: _day, now: now);
      setStart(time.hour * 60 + time.minute);
    }
  }

  void setStart(int minutes) {
    _start = minutes;
    final end = _endBefore;
    _end = end != null && (end > minutes || endsNextDay(minutes, end))
        ? end
        : _usualEnd(minutes);
    _notify();
  }

  static int _usualEnd(int start) => (start + _usualLength) % _dayLength;

  bool get isOvernight =>
      _start != null && _end != null && endsNextDay(_start!, _end!);

  void openEnd() {
    if (_start == null) openStart();
    if (_end == null) setEnd(_usualEnd(_start!));
  }

  void setEnd(int minutes) {
    _end = minutes;
    _notify();
  }

  Future<void> loadCategories() async {
    _hasCategoryFailure = false;
    _notify();
    try {
      _categories = await EventCache.instance.categories();
      // one that was taken away meanwhile has to be chosen again
      if (_category != null && _categoryId == null) _category = null;
    } on Exception {
      _hasCategoryFailure = true;
    }
    _notify();
  }

  // only to warn of a taken place, the server decides
  Future<void> loadOthers() async {
    try {
      final approved = await EventCache.instance.approved();
      _others = [...approved, ...await EventCache.instance.pending()];
      _notify();
    } on ApiException {
      return;
    }
  }

  // steps are counted from zero
  bool isReady(int step) => switch (step) {
    0 =>
      _categoryId != null &&
          !cover.hasFailed &&
          _isFilled(EventField.title) &&
          _isFilled(EventField.organizer) &&
          _isFilled(EventField.about),
    1 =>
      _day != null &&
          _start != null &&
          _end != null &&
          _isFilled(EventField.place) &&
          problem(1) == null,
    _ => problem(2) == null,
  };

  bool _isFilled(EventField field) =>
      _text(field).trim().isNotEmpty && _textProblem(field) == null;

  // what is wrong rather than what is missing
  String? problem(int step) => switch (step) {
    0 =>
      _textProblem(EventField.title) ??
          _textProblem(EventField.organizer) ??
          _textProblem(EventField.about),
    1 => _timeProblem ?? _textProblem(EventField.place) ?? _conflict,
    _ =>
      validateEventRegistrationUrl(_text(EventField.link)) ??
          _textProblem(EventField.kit) ??
          _textProblem(EventField.materials),
  };

  String? _textProblem(EventField field) {
    final strings = EventsL10n.current;
    final (name, limit, hasLines) = switch (field) {
      EventField.title => (strings.name, EventFormLimits.title, false),
      EventField.organizer => (
        strings.organizer,
        EventFormLimits.organizer,
        false,
      ),
      EventField.about => (strings.about, EventFormLimits.description, true),
      EventField.place => (strings.place, EventFormLimits.location, false),
      EventField.kit => (strings.itEquipment, EventFormLimits.resource, true),
      EventField.materials => (
        strings.materials,
        EventFormLimits.resource,
        true,
      ),
      EventField.link => ('', EventFormLimits.registrationUrl, false),
    };
    return validateOptionalEventText(
      _text(field),
      maxLength: limit,
      fieldName: name,
      allowLineBreaks: hasLines,
    );
  }

  String? get _timeProblem {
    final day = _day;
    if (day == null) return null;
    final now = campusNow();
    final isPast = validateEventDate(day, now: now, missingMessage: '');
    final start = _start;
    if (isPast != null || start == null) return isPast;
    final startTime = _timeOf(start);
    return validateEventStartTime(
          date: day,
          startTime: startTime,
          now: now,
          missingMessage: '',
        ) ??
        (_end == null
            ? null
            : validateEventEndTime(
                startTime: startTime,
                endTime: _timeOf(_end!),
                missingMessage: '',
              ));
  }

  static TimeOfDay _timeOf(int minutes) =>
      TimeOfDay(hour: minutes ~/ 60, minute: minutes % 60);

  // another event in the same place at the same time
  String? get _conflict {
    final day = _day;
    final place = _text(EventField.place).trim().toLowerCase();
    if (day == null || _start == null || _end == null || place.isEmpty) {
      return null;
    }
    final start = campusInstant(day, _start!);
    final end = campusInstant(isOvernight ? dayAfter(day, 1) : day, _end!);
    for (final other in _others) {
      final from = eventStartsAt(other);
      final to = eventEndsAt(other);
      if (other.id == editing?.id ||
          other.id == editing?.parentEventId ||
          from == null ||
          to == null ||
          other.location.trim().toLowerCase() != place) {
        continue;
      }
      if (start.isBefore(to) && end.isAfter(from)) {
        return EventsL10n.current.placeTaken(
          other.title,
          timeRange(other.eventTime, other.eventEndTime),
        );
      }
    }
    return null;
  }

  Future<void> send() async {
    try {
      await _sendOnce();
    } on ApiException catch (error) {
      final isLost =
          error.code == RefusalCode.coverExpired ||
          error.code == RefusalCode.coverFailed;
      if (!isLost || cover.bytes == null) rethrow;
      // the server lost the picture, the phone still has it
      await cover.upload();
      if (cover.ref == null) rethrow;
      await _sendOnce();
    }
  }

  Future<void> _sendOnce() async {
    final event = editing;
    final body = _body();
    if (event == null) {
      await EventCache.instance.submit(body);
    } else {
      final replaced = _replaced;
      await EventCache.instance.resubmit(replaced?.parentEventId ?? event.id, {
        ...body,
        'base_event_id': ?replaced?.id,
      });
    }
  }

  // an edit under review is not changed itself, its event gets a new one instead
  EventModel? get _replaced => switch (editing) {
    final event?
        when event.parentEventId != null &&
            event.isUndecided &&
            !event.isNeedsChanges =>
      event,
    _ => null,
  };

  Map<String, dynamic> _body() => {
    'title': _text(EventField.title).trim(),
    'description': _text(EventField.about).trim(),
    'event_date': _dayKey,
    'event_time': clockOf(_start!),
    'event_end_time': clockOf(_end!),
    'location': _text(EventField.place).trim(),
    'category_id': _categoryId,
    'organizer_name': _text(EventField.organizer).trim(),
    'it_equipment': _orNull(EventField.kit),
    'materials': _orNull(EventField.materials),
    'registration_url': _orNull(EventField.link),
    // the same one again when a try is repeated, so it is not sent twice
    'client_request_id': _requestId,
    'cover_ref': ?cover.ref,
    if (cover.removesSaved) 'remove_cover': true,
  };

  String? _orNull(EventField field) {
    final text = _text(field).trim();
    return text.isEmpty ? null : text;
  }

  String? get _dayKey =>
      _day == null ? null : DateFormat('yyyy-MM-dd', 'en').format(_day!);

  String _snapshot() => jsonEncode([
    for (final field in EventField.values) _text(field),
    _dayKey,
    _start,
    _end,
    _category,
  ]);

  EventDraft? draftFor(int userId) => !isChanged
      ? null
      : EventDraft(
          userId: userId,
          clientRequestId: _requestId,
          updatedAt: DateTime.now(),
          title: _text(EventField.title),
          description: _text(EventField.about),
          organizer: _text(EventField.organizer),
          location: _text(EventField.place),
          registrationUrl: _text(EventField.link),
          itEquipment: _text(EventField.kit),
          materials: _text(EventField.materials),
          eventDate: _dayKey,
          startTime: _start == null ? null : clockOf(_start!),
          endTime: _end == null ? null : clockOf(_end!),
          categoryName: _category,
          eventId: editing?.id,
          base: editing == null ? null : _initial,
          cover: cover.isChanged
              ? (cover.removesSaved ? DraftCover.removed : DraftCover.chosen)
              : null,
        );

  // false when the event has changed since the draft was left
  bool restore(EventDraft draft) {
    if (editing != null && draft.base != _initial) return false;
    _requestId = draft.clientRequestId;
    final saved = {
      EventField.title: draft.title,
      EventField.about: draft.description,
      EventField.organizer: draft.organizer,
      EventField.place: draft.location,
      EventField.link: draft.registrationUrl,
      EventField.kit: draft.itEquipment,
      EventField.materials: draft.materials,
    };
    saved.forEach((field, text) => texts[field]!.text = text);
    _day = DateTime.tryParse(draft.eventDate ?? '') ?? _day;
    _start = minutesOfDay(draft.startTime);
    _end = minutesOfDay(draft.endTime);
    _category = draft.categoryName;
    _notify();
    return true;
  }

  void _notify() {
    if (!_isDisposed) notifyListeners();
  }

  @override
  void dispose() {
    _isDisposed = true;
    cover.dispose();
    for (final text in texts.values) {
      text.dispose();
    }
    super.dispose();
  }
}
