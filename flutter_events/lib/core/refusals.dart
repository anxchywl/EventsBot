import '../l10n/events_strings.dart';

// codes of the server that the app acts on
abstract final class RefusalCode {
  static const coverExpired = 'cover_expired';
  static const coverFailed = 'cover_failed';
}

// why the server refused, in the language of the app; the server words it in english
String refusalText(int statusCode, String? code) {
  final strings = EventsL10n.current;
  return switch (code) {
    'place_taken' => strings.placeTakenThen,
    'changed_meanwhile' => strings.changedMeanwhile,
    'event_over' => strings.eventIsOver,
    RefusalCode.coverExpired || RefusalCode.coverFailed => strings.coverLost,
    'cover_too_large' => strings.coverTooLarge,
    'cover_unsupported' => strings.coverUnsupported,
    'request_conflict' => strings.alreadySent,
    'wrong_state' => strings.noLongerPossible,
    'being_decided' => strings.beingDecided,
    'category_missing' => strings.categoryGone,
    'suspended' => strings.accountSuspended,
    'unverified' => strings.emailNotConfirmed,
    _ => switch (statusCode) {
      413 => strings.coverTooLarge,
      422 => strings.checkWhatYouEntered,
      429 => strings.tooManyTries,
      _ => strings.somethingWentWrong,
    },
  };
}
