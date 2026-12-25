import '../models/event_model.dart';
import 'cache_store.dart';

// what has changed since the person last looked, kept with the saved events
abstract final class EventNews {
  static const _mine = 'cache_seen_mine';
  static const _requests = 'cache_seen_requests';
  static const _decided = {'approved', 'needs_changes', 'rejected'};

  static bool hasDecision(List<EventModel>? mine) {
    if (mine == null) return false;
    final seen = CacheStore.readMap(_mine);
    if (seen == null) {
      // nothing is new to someone who opens it for the first time
      markMine(mine);
      return false;
    }
    return mine.any(
      (event) =>
          _decided.contains(event.status) &&
          seen['${event.id}'] != event.status,
    );
  }

  static void markMine(List<EventModel>? mine) {
    if (mine == null) return;
    CacheStore.write(_mine, {
      for (final event in mine) '${event.id}': event.status,
    });
  }

  static bool hasRequest(List<EventModel>? requests) {
    if (requests == null) return false;
    final seen = CacheStore.readMap(_requests) ?? const {};
    return requests.any(
      (event) => _isWaiting(event) && seen['${event.id}'] != _stateOf(event),
    );
  }

  static void markRequests(List<EventModel>? requests) {
    if (requests == null) return;
    CacheStore.write(_requests, {
      for (final event in requests)
        if (_isWaiting(event)) '${event.id}': _stateOf(event),
    });
  }

  static bool _isWaiting(EventModel event) =>
      event.isPending || event.isResubmitted;

  static String _stateOf(EventModel event) =>
      '${event.status} ${event.version ?? ''}';
}
