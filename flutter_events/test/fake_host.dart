import 'package:events_feature/app.dart';

class FakeHostTokenException implements Exception {
  const FakeHostTokenException(this.code);

  final Object code;
}

class FakeHost {
  FakeHost({
    this.accountId = 'uid-1',
    this.tokens = const ['host-token'],
    this.refreshResult = false,
  });

  final String accountId;
  final List<String> tokens;
  final bool refreshResult;
  int tokenCalls = 0;
  int expiryCalls = 0;

  late final EventsHostSession session = EventsHostSession(
    accountId: accountId,
    idToken: ({bool forceRefresh = false}) async {
      final index = tokenCalls < tokens.length ? tokenCalls : tokens.length - 1;
      tokenCalls++;
      return tokens[index];
    },
    onSessionExpired: () async {
      expiryCalls++;
      return refreshResult;
    },
  );
}
