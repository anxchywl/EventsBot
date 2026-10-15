import 'dart:async';
import 'dart:io';

import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/core/realtime_updates.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'fake_host.dart';

void main() {
  late HttpServer server;
  late List<String?> bearers;
  late List<int> statuses;
  late StreamController<void> requests;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await AuthStore.init();
    await CacheStore.init();
    bearers = [];
    statuses = [HttpStatus.ok];
    requests = StreamController<void>.broadcast();
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      final status =
          statuses[bearers.length < statuses.length
              ? bearers.length
              : statuses.length - 1];
      bearers.add(request.headers.value(HttpHeaders.authorizationHeader));
      request.response.statusCode = status;
      if (status == HttpStatus.ok) {
        request.response.headers.contentType = ContentType(
          'text',
          'event-stream',
        );
        await request.response.flush();
      } else {
        await request.response.close();
      }
      requests.add(null);
    });
    EventsApi.baseUrl = 'http://127.0.0.1:${server.port}';
  });

  tearDown(() async {
    await AuthStore.clear();
    await server.close(force: true);
    await requests.close();
  });

  Future<void> connect(FakeHost host) async {
    AuthStore.useHost(host.session);
    // saving the profile is what connects the stream in a host
    await AuthStore.saveHost(role: 'user', userId: 7);
    RealtimeUpdates.instance.ensureConnected();
  }

  test('a host connect awaits the id token once and sends it', () async {
    final host = FakeHost(tokens: ['stream-token']);
    await connect(host);

    await requests.stream.first;
    expect(bearers, ['Bearer stream-token']);
    expect(host.tokenCalls, 1);
  });

  test('a 401 asks the host once and reconnects with a new token', () async {
    statuses = [HttpStatus.unauthorized, HttpStatus.ok];
    final host = FakeHost(tokens: ['stale', 'fresh'], refreshResult: true);
    await connect(host);

    await requests.stream.take(2).last.timeout(const Duration(seconds: 10));
    expect(bearers, ['Bearer stale', 'Bearer fresh']);
    expect(host.expiryCalls, 1);
    expect(AuthStore.isLoggedIn, isTrue);
  });

  test('a 401 the host cannot refresh expires the session', () async {
    statuses = [HttpStatus.unauthorized];
    final host = FakeHost(refreshResult: false);
    final expired = Completer<void>();
    void onExpiry() {
      if (!expired.isCompleted) expired.complete();
    }

    AuthStore.sessionExpiryChanges.addListener(onExpiry);
    addTearDown(() => AuthStore.sessionExpiryChanges.removeListener(onExpiry));
    await connect(host);

    await expired.future.timeout(const Duration(seconds: 5));
    expect(host.expiryCalls, 1);
    expect(bearers, hasLength(1));
    expect(AuthStore.isLoggedIn, isFalse);
  });

  test('a second 401 expires the session without another refresh', () async {
    statuses = [HttpStatus.unauthorized, HttpStatus.unauthorized];
    final host = FakeHost(tokens: ['stale', 'fresh'], refreshResult: true);
    final expired = Completer<void>();
    void onExpiry() {
      if (!expired.isCompleted) expired.complete();
    }

    AuthStore.sessionExpiryChanges.addListener(onExpiry);
    addTearDown(() => AuthStore.sessionExpiryChanges.removeListener(onExpiry));
    await connect(host);

    await expired.future.timeout(const Duration(seconds: 5));
    expect(bearers, ['Bearer stale', 'Bearer fresh']);
    expect(host.expiryCalls, 1);
    expect(AuthStore.isLoggedIn, isFalse);
  });
}
