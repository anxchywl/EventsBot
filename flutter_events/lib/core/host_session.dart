typedef EventsIdToken = Future<String> Function({bool forceRefresh});

class EventsHostSession {
  const EventsHostSession({
    required this.idToken,
    required this.accountId,
    required this.onSessionExpired,
  });

  // awaited for every request and never stored, the host refreshes it
  final EventsIdToken idToken;

  // module state is keyed on the account, never on the rotating token
  final String accountId;

  // true when the host refreshed the session and the request may be sent again
  final Future<bool> Function() onSessionExpired;
}
