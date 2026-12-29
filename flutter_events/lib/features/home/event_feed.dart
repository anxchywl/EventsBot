import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

// one cached list with what a page has to say about it
class EventFeed extends ChangeNotifier {
  EventFeed._({
    required List<EventModel>? Function() peek,
    required Future<List<EventModel>> Function({bool force}) load,
    required DateTime? Function() fetchedAt,
    Listenable? changes,
  }) : _peek = peek,
       _load = load,
       _fetchedAt = fetchedAt,
       _changes = changes {
    _items = _peek();
    _changes?.addListener(_onCacheChanged);
  }

  EventFeed.approved()
    : this._(
        peek: EventCache.instance.peekApproved,
        load: EventCache.instance.approved,
        fetchedAt: EventCache.instance.fetchedAtApproved,
        changes: EventCache.instance,
      );

  EventFeed.past()
    : this._(
        peek: EventCache.instance.peekPast,
        load: EventCache.instance.past,
        fetchedAt: EventCache.instance.fetchedAtPast,
        changes: EventCache.instance,
      );

  EventFeed.mine()
    : this._(
        peek: EventCache.instance.peekMy,
        load: EventCache.instance.my,
        fetchedAt: EventCache.instance.fetchedAtMy,
        changes: EventCache.instance,
      );

  EventFeed.memory(List<EventModel> Function() items)
    : this._(
        peek: items,
        load: ({force = false}) async => items(),
        fetchedAt: () => null,
      );

  final List<EventModel>? Function() _peek;
  final Future<List<EventModel>> Function({bool force}) _load;
  final DateTime? Function() _fetchedAt;
  final Listenable? _changes;

  List<EventModel>? _items;
  String? _error;
  bool _isStale = false;
  bool _isDisposed = false;

  // null until there is something to show
  List<EventModel>? get items => _items;

  // only while nothing can be shown instead
  String? get error => _items == null ? _error : null;

  // old enough to say so
  bool get isStale => _isStale;

  // true once the server has answered
  Future<bool> refresh({bool force = false}) async {
    if (_error != null) {
      _error = null;
      _notify();
    }
    try {
      _items = await _load(force: force);
      _isStale = false;
      _notify();
      return true;
    } on Exception catch (error) {
      _fail(error);
      return false;
    }
  }

  void _fail(Exception error) {
    final fetchedAt = _fetchedAt();
    _items = _peek();
    _isStale =
        fetchedAt != null &&
        DateTime.now().difference(fetchedAt) > CacheTtl.stalenessThreshold;
    _error = error is ApiException
        ? error.message
        : EventsL10n.current.somethingWentWrong;
    _notify();
  }

  // a list marked as stale by the change is asked for again
  void _onCacheChanged() {
    _items = _peek() ?? _items;
    _notify();
    unawaited(refresh());
  }

  void _notify() {
    if (!_isDisposed) notifyListeners();
  }

  @override
  void dispose() {
    _isDisposed = true;
    _changes?.removeListener(_onCacheChanged);
    super.dispose();
  }
}
