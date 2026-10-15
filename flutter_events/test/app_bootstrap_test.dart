import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:events_feature/app.dart';
import 'package:events_feature/core/api_client.dart';
import 'package:events_feature/core/auth_store.dart';
import 'package:events_feature/core/cache_store.dart';
import 'package:events_feature/core/constants.dart';
import 'package:events_feature/core/dev_session.dart';
import 'package:events_feature/core/event_draft_store.dart';
import 'package:events_feature/core/exceptions.dart';
import 'package:events_feature/features/shell/app_shell.dart';
import 'package:events_feature/features/submit/submit_screen.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:firebase_core_platform_interface/firebase_core_platform_interface.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:numer_ui/compat.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'fake_host.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    resetEventsFeatureRuntimeForTesting();
    EventsApi.baseUrl = 'http://events.test';
    AuthStore.useHost(null);
    await AuthStore.init();
    await CacheStore.init();
  });

  test('development access cannot be enabled outside debug mode', () {
    expect(
      developmentAccessAllowed(isDebugMode: false, requested: true),
      isFalse,
    );
    expect(
      developmentAccessAllowed(isDebugMode: true, requested: false),
      isFalse,
    );
    expect(
      developmentAccessAllowed(isDebugMode: true, requested: true),
      isTrue,
    );
  });

  test('creator lifecycle actions only appear in valid states', () {
    EventModel event(String status) => EventModel(
      id: 1,
      publicToken: 'token',
      title: 'Title',
      description: 'Description',
      eventDate: '2099-05-01',
      eventTime: '18:00',
      eventEndTime: '20:00',
      location: 'Block C',
      category: 'Tech',
      organizerName: 'Club',
      status: status,
    );

    for (final status in [
      'pending',
      'approved',
      'needs_changes',
      'resubmitted',
    ]) {
      expect(event(status).canCreatorCancel, isTrue, reason: status);
      expect(event(status).canCreatorDelete, isFalse, reason: status);
    }
    for (final status in ['cancelled', 'rejected']) {
      expect(event(status).canCreatorCancel, isFalse, reason: status);
      expect(event(status).canCreatorDelete, isTrue, reason: status);
    }
    expect(event('archived').canCreatorCancel, isFalse);
    expect(event('archived').canCreatorDelete, isFalse);
  });

  test('owner analytics uses the owner endpoint response directly', () async {
    var requests = 0;
    addTearDown(() => setApiClientForTesting(http.Client()));
    setApiClientForTesting(
      MockClient((request) async {
        requests++;
        expect(request.url.path, '/api/flutter/events/42/analytics');
        return http.Response(
          jsonEncode({
            'event_id': 42,
            'engagement': {'views': 3},
            'moderation': {'review_iterations': 1, 'history': []},
          }),
          200,
        );
      }),
    );

    final analytics = await fetchOwnerEventAnalytics(42);

    expect(requests, 1);
    expect(analytics['event_id'], 42);
    expect(
      (analytics['moderation'] as Map<String, dynamic>)['review_iterations'],
      1,
    );
  });

  testWidgets('standalone debug host opens the development shell', (
    tester,
  ) async {
    await tester.pumpWidget(const EventsApp());

    expect(find.byType(AppShell), findsOneWidget);
    expect(find.text('Session required'), findsNothing);
  });

  testWidgets('debug shell does not trigger standalone sign-in automatically', (
    tester,
  ) async {
    var signInCalls = 0;
    await tester.pumpWidget(
      EventsApp(
        onStandaloneSignIn: () async {
          signInCalls++;
        },
      ),
    );

    expect(find.byType(AppShell), findsOneWidget);
    expect(signInCalls, 0);
  });

  testWidgets('shell navigation remains focusable with accessible labels', (
    tester,
  ) async {
    await _pumpShell(tester, size: const Size(360, 640));

    for (final label in ['Events', 'Requests', 'Analytics']) {
      final tooltip = find.byTooltip(label);
      expect(tooltip, findsOneWidget, reason: label);
      final control = find.descendant(
        of: tooltip,
        matching: find.byType(InkWell),
      );
      expect(control, findsOneWidget, reason: label);
      expect(tester.widget<InkWell>(control).canRequestFocus, isTrue);
      expect(tester.widget<Tooltip>(tooltip).excludeFromSemantics, isTrue);
      final semantics = find.descendant(
        of: tooltip,
        matching: find.byWidgetPredicate(
          (widget) =>
              widget is Semantics &&
              widget.properties.label == label &&
              widget.properties.button == true,
        ),
      );
      expect(semantics, findsOneWidget, reason: label);
      expect(tester.widget<Semantics>(semantics).properties.label, label);
      expect(tester.widget<Semantics>(semantics).excludeSemantics, isTrue);
    }
    final search = find.byWidgetPredicate(
      (widget) =>
          widget is TextField &&
          widget.decoration?.labelText == 'Search events',
      skipOffstage: false,
    );
    expect(search, findsOneWidget);
    final sortRow = find.byWidgetPredicate(
      (widget) => widget is NumerRow && widget.title == 'Sorting',
      skipOffstage: false,
    );
    expect(sortRow, findsOneWidget);
    expect(tester.getSize(sortRow).height, greaterThanOrEqualTo(48));
    await _disposeShell(tester);
  });

  testWidgets(
    'compact shell supports two-times text scaling without overflow',
    (tester) async {
      await _pumpShell(
        tester,
        size: const Size(320, 568),
        textScaler: const TextScaler.linear(2),
      );

      expect(tester.takeException(), isNull);
      expect(find.text('Events'), findsWidgets);
      expect(
        tester.getSize(find.byType(IndexedStack)).height,
        greaterThan(400),
      );
      await _disposeShell(tester);
    },
  );

  testWidgets('wide hosts keep feature content at a readable width', (
    tester,
  ) async {
    await _pumpShell(tester, size: const Size(1200, 800));

    expect(tester.getSize(find.byType(IndexedStack)).width, 840);
    expect(tester.takeException(), isNull);
    await _disposeShell(tester);
  });

  testWidgets('embedded navigation follows the host dark surface', (
    tester,
  ) async {
    await _pumpShell(
      tester,
      size: const Size(800, 700),
      brightness: Brightness.dark,
    );

    final scaffold = tester.widget<Scaffold>(find.byType(Scaffold).first);
    final navigation = scaffold.bottomNavigationBar! as Container;
    final decoration = navigation.decoration! as BoxDecoration;
    final context = tester.element(find.byType(Scaffold).first);
    expect(decoration.color, AppColors.of(context).surfaceDark);
    await _disposeShell(tester);
  });

  testWidgets('dirty event forms require an explicit discard decision', (
    tester,
  ) async {
    await _pumpSubmitRoute(tester);
    final locationField = find.byWidgetPredicate(
      (widget) => widget is AppTextField && widget.label == 'Place',
    );
    final location = find.descendant(
      of: locationField,
      matching: find.byType(TextFormField),
    );
    await tester.enterText(location, 'Main hall');
    tester.testTextInput.hide();
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pump();

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();

    expect(find.text('Unsaved changes'), findsOneWidget);
    await tester.tap(find.text('Keep editing'));
    await tester.pumpAndSettle();
    expect(find.byType(SubmitScreen), findsOneWidget);

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    await tester.tap(find.text('Discard'));
    await tester.pumpAndSettle();
    expect(find.byType(SubmitScreen), findsNothing);
    expect(find.text('Host'), findsOneWidget);
  });

  testWidgets('prefilled event values are not treated as unsaved changes', (
    tester,
  ) async {
    final event = EventModel(
      id: 42,
      publicToken: 'token',
      title: 'Orientation',
      description: 'Welcome session',
      eventDate: '2099-09-10',
      eventTime: '10:00',
      eventEndTime: '11:00',
      location: 'Main hall',
      category: 'Community',
      organizerName: 'Student Life',
      status: 'needs_changes',
    );
    await _pumpSubmitRoute(tester, initialEvent: event);

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();

    expect(find.text('Unsaved changes'), findsNothing);
    expect(find.byType(SubmitScreen), findsNothing);
    expect(find.text('Host'), findsOneWidget);
  });

  testWidgets('dirty event sheets block barrier dismissal', (tester) async {
    await _pumpSubmitRoute(tester, asSheet: true);
    final locationField = find.byWidgetPredicate(
      (widget) => widget is AppTextField && widget.label == 'Place',
    );
    await tester.enterText(
      find.descendant(of: locationField, matching: find.byType(TextFormField)),
      'Main hall',
    );
    tester.testTextInput.hide();
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pump();

    await tester.tapAt(const Offset(8, 8));
    await tester.pumpAndSettle();

    expect(find.text('Unsaved changes'), findsOneWidget);
    await tester.tap(find.text('Keep editing'));
    await tester.pumpAndSettle();
    expect(find.byType(SubmitScreen), findsOneWidget);
  });

  testWidgets('unfinished create drafts can be restored after a refresh', (
    tester,
  ) async {
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
    await EventDraftStore.save(
      EventDraft(
        userId: 7,
        clientRequestId: 'persisted-request-id',
        updatedAt: DateTime.now(),
        currentStep: 0,
        title: '',
        description: '',
        organizer: '',
        location: 'Main hall',
        registrationUrl: '',
        itEquipment: '',
        materials: '',
      ),
    );

    await _pumpSubmitRoute(tester);
    expect(find.text('Restore draft?'), findsOneWidget);
    await tester.tap(find.text('Restore'));
    await tester.pumpAndSettle();

    final locationField = find.byWidgetPredicate(
      (widget) => widget is AppTextField && widget.label == 'Place',
    );
    final locationInput = find.descendant(
      of: locationField,
      matching: find.byType(TextFormField),
    );
    expect(
      tester.widget<TextFormField>(locationInput).controller?.text,
      'Main hall',
    );
    await tester.pumpWidget(const SizedBox.shrink());
    await AuthStore.clear();
    await tester.pump();
  });

  testWidgets('create forms persist changes before process replacement', (
    tester,
  ) async {
    await AuthStore.save(token: 'user-token', role: 'user', userId: 7);
    await _pumpSubmitRoute(tester);
    final locationField = find.byWidgetPredicate(
      (widget) => widget is AppTextField && widget.label == 'Place',
    );
    await tester.enterText(
      find.descendant(of: locationField, matching: find.byType(TextFormField)),
      'Main hall',
    );
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();

    final draft = await EventDraftStore.load(7);
    expect(draft?.location, 'Main hall');
    expect(draft?.clientRequestId, isNotEmpty);
    await AuthStore.clear();
    await tester.pump();
  });

  testWidgets('host session resolves its authoritative role before mounting', (
    tester,
  ) async {
    final host = FakeHost(tokens: ['numer-token']);
    setApiClientForTesting(
      MockClient((request) async {
        expect(request.headers['authorization'], 'Bearer numer-token');
        if (request.url.path == '/api/flutter/auth/session') {
          return _profile(17, 'admin');
        }
        return http.Response('[]', 200);
      }),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(EventsApi.baseUrl, 'http://events.test');
    expect(AuthStore.token, isNull);
    expect(AuthStore.userId, 17);
    expect(AuthStore.role, 'admin');
    expect(
      (await SharedPreferences.getInstance()).getString('auth_token'),
      isNull,
    );
    expect(find.text('Session required'), findsNothing);

    await tester.pumpWidget(const SizedBox());
    await AuthStore.clear();
  });

  testWidgets('offline startup shows a connection error and can retry', (
    tester,
  ) async {
    final host = FakeHost();
    var attempts = 0;
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path != '/api/flutter/auth/session') {
          return http.Response('[]', 200);
        }
        if (++attempts == 1) throw const SocketException('offline');
        return _profile(17, 'user');
      }),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pumpAndSettle();

    expect(find.text('No connection'), findsOneWidget);
    expect(
      find.text('No connection. Check your network and try again.'),
      findsOneWidget,
    );
    expect(find.text('Session required'), findsNothing);
    expect(host.expiryCalls, 0);

    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();

    expect(attempts, 2);
    expect(AuthStore.userId, 17);
    expect(find.text('No connection'), findsNothing);
    expect(host.expiryCalls, 0);
    await tester.pumpWidget(const SizedBox());
    await AuthStore.clear();
  });

  testWidgets('offline host token refresh shows No connection and can retry', (
    tester,
  ) async {
    var tokenCalls = 0;
    var expiryCalls = 0;
    var requests = 0;
    final session = EventsHostSession(
      accountId: 'uid-1',
      idToken: ({bool forceRefresh = false}) async {
        if (++tokenCalls == 1) {
          throw FirebaseException(
            plugin: 'firebase_auth',
            code: 'network-request-failed',
          );
        }
        return 'host-token';
      },
      onSessionExpired: () async {
        expiryCalls++;
        return false;
      },
    );
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path == '/api/flutter/auth/session') {
          requests++;
          return _profile(17, 'user');
        }
        return http.Response('[]', 200);
      }),
    );

    await tester.pumpWidget(_hostApp(session));
    await tester.pumpAndSettle();

    expect(find.text('No connection'), findsOneWidget);
    expect(requests, 0);

    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();

    expect(requests, 1);
    expect(AuthStore.userId, 17);
    expect(find.text('No connection'), findsNothing);
    expect(expiryCalls, 0);
    await tester.pumpWidget(const SizedBox());
    await AuthStore.clear();
  });

  testWidgets('HTTP 403 shows access denied without Retry', (tester) async {
    final host = FakeHost();
    var requests = 0;
    setApiClientForTesting(
      MockClient((_) async {
        requests++;
        return http.Response(jsonEncode({'detail': 'Account suspended'}), 403);
      }),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pumpAndSettle();

    expect(find.text('Your account can’t access Events.'), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
    expect(find.text('Access denied'), findsOneWidget);
    expect(find.text('Account suspended'), findsNothing);
    expect(host.expiryCalls, 0);
    expect(requests, 1);
  });

  for (final (status, detail, message) in [
    (500, 'Internal Server Error', 'Events could not start. Try again.'),
    (503, 'Identity service unavailable', 'Events could not start. Try again.'),
  ]) {
    testWidgets('HTTP $status at startup shows Events unavailable', (
      tester,
    ) async {
      final host = FakeHost();
      var attempts = 0;
      setApiClientForTesting(
        MockClient((_) async {
          attempts++;
          return http.Response(jsonEncode({'detail': detail}), status);
        }),
      );

      await tester.pumpWidget(_hostApp(host.session));
      await tester.pumpAndSettle();

      expect(find.text('Events unavailable'), findsOneWidget);
      expect(find.text(message), findsOneWidget);
      expect(find.text(detail), findsNothing);
      expect(find.text('Session required'), findsNothing);
      expect(host.expiryCalls, 0);

      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();

      expect(attempts, 2);
      expect(find.text('Events unavailable'), findsOneWidget);
      expect(host.expiryCalls, 0);
    });
  }

  testWidgets('opening without a session shows Session required', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(theme: _theme, home: const EventsFeature.standalone()),
    );

    expect(find.text('Session required'), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
  });

  testWidgets('expired host session is reported once without a retry loop', (
    tester,
  ) async {
    final host = FakeHost();
    setApiClientForTesting(
      MockClient(
        (_) async =>
            http.Response(jsonEncode({'detail': 'Invalid session'}), 401),
      ),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pump();
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }

    expect(find.text('Signed out of Events'), findsOneWidget);
    expect(find.text(_expiredMessage), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
    expect(host.expiryCalls, 1);
    await tester.pump(const Duration(seconds: 1));
    expect(host.expiryCalls, 1);
  });

  testWidgets('a blank host token is rejected once and shown as expired', (
    tester,
  ) async {
    var requests = 0;
    final host = FakeHost(tokens: ['   ']);
    setApiClientForTesting(
      MockClient((request) async {
        requests++;
        expect(request.headers['authorization'], 'Bearer    ');
        return http.Response(jsonEncode({'detail': 'Invalid session'}), 401);
      }),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pumpAndSettle();

    expect(requests, 1);
    expect(host.expiryCalls, 1);
    expect(find.text(_expiredMessage), findsOneWidget);
  });

  testWidgets('a replacement account invalidates an in-flight bootstrap', (
    tester,
  ) async {
    final requestStarted = Completer<void>();
    final releaseResponse = Completer<void>();
    final oldHost = FakeHost(accountId: 'uid-old', tokens: ['old-token']);
    final newHost = FakeHost(accountId: 'uid-new', tokens: ['new-token']);
    setApiClientForTesting(
      MockClient((request) async {
        if (request.headers['authorization'] != 'Bearer old-token') {
          return http.Response(jsonEncode({'detail': 'Invalid session'}), 401);
        }
        requestStarted.complete();
        await releaseResponse.future;
        return _profile(17, 'admin');
      }),
    );

    await tester.pumpWidget(_hostApp(oldHost.session));
    await requestStarted.future;
    await tester.pumpWidget(_hostApp(newHost.session));
    releaseResponse.complete();
    await tester.pumpAndSettle();

    expect(AuthStore.userId, isNull);
    expect(oldHost.expiryCalls, 0);
    expect(newHost.expiryCalls, 1);
    expect(find.text(_expiredMessage), findsOneWidget);
  });

  testWidgets('a new token for the same account does not bootstrap again', (
    tester,
  ) async {
    var bootstraps = 0;
    final first = FakeHost(tokens: ['first-token']);
    final second = FakeHost(tokens: ['second-token']);
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path == '/api/flutter/auth/session') {
          bootstraps++;
          return _profile(17, 'user');
        }
        return http.Response('[]', 200);
      }),
    );

    await tester.pumpWidget(_hostApp(first.session));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pumpWidget(_hostApp(second.session));
    await tester.pump(const Duration(milliseconds: 50));

    expect(bootstraps, 1);
    expect(identical(AuthStore.host, second.session), isTrue);
    expect(AuthStore.userId, 17);

    await tester.pumpWidget(const SizedBox());
    await AuthStore.clear();
  });

  testWidgets('another account clears the stored profile and bootstraps', (
    tester,
  ) async {
    var bootstraps = 0;
    final releaseSecond = Completer<void>();
    final first = FakeHost(accountId: 'uid-1', tokens: ['first-token']);
    final second = FakeHost(accountId: 'uid-2', tokens: ['second-token']);
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path != '/api/flutter/auth/session') {
          return http.Response('[]', 200);
        }
        bootstraps++;
        if (request.headers['authorization'] == 'Bearer first-token') {
          return _profile(17, 'admin');
        }
        await releaseSecond.future;
        return _profile(18, 'user');
      }),
    );

    await tester.pumpWidget(_hostApp(first.session));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(AuthStore.userId, 17);

    await tester.pumpWidget(_hostApp(second.session));
    await tester.pump(const Duration(milliseconds: 50));
    expect(bootstraps, 2);
    expect(AuthStore.userId, isNull);
    expect(AuthStore.role, isNull);

    releaseSecond.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(AuthStore.userId, 18);
    expect(AuthStore.role, 'user');

    await tester.pumpWidget(const SizedBox());
    await AuthStore.clear();
  });

  testWidgets('disposing the feature releases its host session', (
    tester,
  ) async {
    final host = FakeHost();
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path == '/api/flutter/auth/session') {
          return _profile(17, 'user');
        }
        return http.Response('[]', 200);
      }),
    );

    await tester.pumpWidget(_hostApp(host.session));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(identical(AuthStore.host, host.session), isTrue);

    await tester.pumpWidget(const SizedBox());
    expect(AuthStore.host, isNull);
    expect(AuthStore.isLoggedIn, isFalse);
    await AuthStore.clear();
  });

  test('a late 401 cannot clear a replacement session', () async {
    final requestStarted = Completer<void>();
    final releaseResponse = Completer<void>();
    setApiClientForTesting(
      MockClient((_) async {
        requestStarted.complete();
        await releaseResponse.future;
        return http.Response(jsonEncode({'detail': 'Expired'}), 401);
      }),
    );
    await AuthStore.save(token: 'old-token', role: 'user', userId: 1);

    final oldRequest = fetchCategories();
    await requestStarted.future;
    await AuthStore.save(token: 'replacement-token', role: 'user', userId: 1);
    releaseResponse.complete();

    await expectLater(oldRequest, throwsA(isA<UnauthorizedException>()));
    expect(AuthStore.token, 'replacement-token');
    expect(AuthStore.isLoggedIn, isTrue);
  });

  test('network failures use a retryable user-facing exception', () async {
    setApiClientForTesting(
      MockClient((_) async => throw const SocketException('offline')),
    );

    await expectLater(
      bootstrapSession(),
      throwsA(
        isA<NetworkException>().having(
          (error) => error.message,
          'message',
          'No connection. Check your network and try again.',
        ),
      ),
    );
  });

  test('nested rate-limit errors preserve the server message', () async {
    setApiClientForTesting(
      MockClient(
        (_) async => http.Response(
          jsonEncode({
            'detail': {
              'detail': 'Too many attempts. Try again later.',
              'retry_after': 60,
            },
          }),
          429,
        ),
      ),
    );

    await expectLater(
      login('membertest@example.edu', 'password'),
      throwsA(
        isA<ApiException>().having(
          (error) => error.message,
          'message',
          'Too many attempts. Try again later.',
        ),
      ),
    );
  });

  test('development session replaces an expired cached token', () async {
    final prefs = await SharedPreferences.getInstance();
    await AuthStore.save(token: 'expired-dev-token', role: 'user', userId: 1);
    await prefs.setString(
      'dev_session_user',
      jsonEncode({
        'token': 'expired-dev-token',
        'role': 'user',
        'first_name': 'Member',
        'user_id': 1,
        'is_verified': true,
      }),
    );
    setApiClientForTesting(
      MockClient((request) async {
        if (request.url.path == '/api/flutter/auth/session') {
          return http.Response(jsonEncode({'detail': 'Expired'}), 401);
        }
        expect(request.url.path, '/api/flutter/auth/login');
        return http.Response(
          jsonEncode({
            'token': 'fresh-dev-token',
            'role': 'user',
            'first_name': 'Member',
            'user_id': 1,
            'is_verified': true,
          }),
          200,
        );
      }),
    );

    await ensureDevSession();

    expect(AuthStore.token, 'fresh-dev-token');
    expect(prefs.getString('dev_session_user'), contains('fresh-dev-token'));
  });

  test('development session keeps cached access while offline', () async {
    await AuthStore.save(token: 'offline-token', role: 'user', userId: 1);
    setApiClientForTesting(
      MockClient((_) async => throw const SocketException('offline')),
    );

    await ensureDevSession();

    expect(AuthStore.token, 'offline-token');
    expect(AuthStore.isLoggedIn, isTrue);
  });
}

const _expiredMessage =
    'Your NUmer session has ended. Go back and open Events again.';

Widget _hostApp(EventsHostSession session) {
  return MaterialApp(
    theme: _theme,
    home: EventsFeature(
      session: session,
      baseUrl: Uri.parse('http://events.test/'),
    ),
  );
}

http.Response _profile(int userId, String role) {
  return http.Response(
    jsonEncode({
      'user_id': userId,
      'role': role,
      'first_name': 'Aruzhan',
      'is_verified': true,
    }),
    200,
  );
}

final ThemeData _theme = NumerTheme.build(
  seed: Colors.indigo,
  brightness: Brightness.light,
);

Future<void> _pumpShell(
  WidgetTester tester, {
  required Size size,
  TextScaler textScaler = TextScaler.noScaling,
  Brightness brightness = Brightness.light,
}) async {
  setApiClientForTesting(
    MockClient((request) async {
      if (request.url.path == '/api/flutter/events/categories' ||
          request.url.path == '/api/flutter/events' ||
          request.url.path == '/api/flutter/events/my' ||
          request.url.path == '/api/flutter/events/pending') {
        return http.Response('[]', 200);
      }
      return http.Response(
        jsonEncode({'detail': 'Unavailable in widget test'}),
        503,
      );
    }),
  );
  await AuthStore.save(token: 'admin-token', role: 'admin', userId: 7);
  await tester.binding.setSurfaceSize(size);
  addTearDown(() async {
    await tester.binding.setSurfaceSize(null);
    await AuthStore.clear();
  });

  await tester.pumpWidget(
    MaterialApp(
      theme: NumerTheme.build(seed: Colors.indigo, brightness: brightness),
      home: MediaQuery(
        data: MediaQueryData(size: size, textScaler: textScaler),
        child: const AppShell(),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
}

Future<void> _disposeShell(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox.shrink());
  await AuthStore.clear();
  await tester.pump();
}

Future<void> _pumpSubmitRoute(
  WidgetTester tester, {
  EventModel? initialEvent,
  bool asSheet = false,
}) async {
  await CacheStore.clearAll();
  setApiClientForTesting(
    MockClient((request) async {
      if (request.url.path == '/api/flutter/events/categories') {
        return http.Response(
          jsonEncode([
            {'id': 1, 'name': 'Community', 'slug': 'community'},
          ]),
          200,
        );
      }
      if (request.url.path == '/api/flutter/events') {
        return http.Response('[]', 200);
      }
      return http.Response(jsonEncode({'detail': 'Not found'}), 404);
    }),
  );

  await tester.pumpWidget(
    MaterialApp(
      theme: _theme,
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            onPressed: () {
              if (asSheet) {
                unawaited(
                  showModalBottomSheet<void>(
                    context: context,
                    isScrollControlled: true,
                    builder: (_) =>
                        SubmitScreen(initialEvent: initialEvent, asSheet: true),
                  ),
                );
                return;
              }
              unawaited(
                Navigator.push(
                  context,
                  MaterialPageRoute<void>(
                    builder: (_) => SubmitScreen(initialEvent: initialEvent),
                  ),
                ),
              );
            },
            child: const Text('Host'),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('Host'));
  await tester.pumpAndSettle();
  expect(find.byType(SubmitScreen), findsOneWidget);
}
