import 'dart:async';

import 'package:numer_ui/compat.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'core/campus_time.dart';
import 'core/api_client.dart';
import 'core/auth_store.dart';
import 'core/cache_store.dart';
import 'core/constants.dart';
import 'core/event_reminders.dart';
import 'core/exceptions.dart';
import 'core/host_session.dart';
import 'core/realtime_updates.dart';
import 'features/home/day_strip.dart';
import 'features/home/event_list_skeleton.dart';
import 'features/home/events_home_screen.dart';
import 'l10n/events_strings.dart';
import 'models/event_model.dart';

export 'core/host_session.dart';

part 'sample_events_feature.dart';
part 'standalone_app.dart';

enum _StartupFailure { offline, forbidden, unavailable }

Future<void>? _runtimeInitialization;

Future<void> initializeEventsFeature() {
  final existingInitialization = _runtimeInitialization;
  if (existingInitialization != null) return existingInitialization;

  late final Future<void> initialization;
  initialization = () async {
    try {
      await AuthStore.init();
      await CacheStore.init();
    } catch (_) {
      if (identical(_runtimeInitialization, initialization)) {
        _runtimeInitialization = null;
      }
      rethrow;
    }
  }();
  _runtimeInitialization = initialization;
  return initialization;
}

@visibleForTesting
void resetEventsFeatureRuntimeForTesting() {
  _runtimeInitialization = null;
}

class EventsFeature extends StatefulWidget {
  const EventsFeature({
    super.key,
    required EventsHostSession session,
    required Uri this.baseUrl,
    this.reminders,
    this.initialEventToken,
    this.openLink,
    this.accountAction,
  }) : _session = session,
       onDevelopmentRoleSwitch = null;

  const EventsFeature.standalone({super.key, this.onDevelopmentRoleSwitch})
    : _session = null,
      baseUrl = null,
      reminders = null,
      initialEventToken = null,
      openLink = null,
      accountAction = null;

  factory EventsFeature.sample({
    Key? key,
    required List<Map<String, dynamic>> events,
  }) = _SampleEventsFeature;

  final EventsHostSession? _session;
  final Uri? baseUrl;
  final Future<void> Function()? onDevelopmentRoleSwitch;
  final EventsReminders? reminders;
  final String? initialEventToken;

  // opens a registration page, without it the address is copied
  final Future<bool> Function(Uri)? openLink;

  // stands in the header of my events instead of the telegram link
  final Widget? accountAction;

  @override
  State<EventsFeature> createState() => _EventsFeatureState();
}

class _EventsFeatureState extends State<EventsFeature> {
  bool _loading = false;
  bool _ready = false;
  // kept across account switches, which remount the tabs, so one news tap opens the event once
  String? _handledEventToken;
  bool _expired = false;
  _StartupFailure? _failure;
  int _attempt = 0;

  // the pages start anew when the person turns out to be someone else
  int _access = 0;

  @override
  void initState() {
    super.initState();
    AuthStore.sessionExpiryChanges.addListener(_onSessionExpired);
    HostReminders.current = widget.reminders;
    final session = widget._session;
    if (session == null) {
      _ready = AuthStore.isLoggedIn;
      return;
    }
    _useBaseUrl();
    AuthStore.useHost(session);
    unawaited(_bootstrapHostSession());
  }

  @override
  void didUpdateWidget(covariant EventsFeature oldWidget) {
    super.didUpdateWidget(oldWidget);
    HostReminders.current = widget.reminders;
    if (widget.initialEventToken != oldWidget.initialEventToken) {
      _handledEventToken = null;
    }
    final session = widget._session;
    if (session == null) return;
    if (widget.baseUrl != oldWidget.baseUrl) _useBaseUrl();
    if (oldWidget._session?.accountId == session.accountId) {
      AuthStore.useHost(session);
      return;
    }
    unawaited(_bootstrapHostSession(switchAccount: true));
  }

  @override
  void dispose() {
    _attempt++;
    AuthStore.sessionExpiryChanges.removeListener(_onSessionExpired);
    if (identical(HostReminders.current, widget.reminders)) {
      HostReminders.current = null;
    }
    final session = widget._session;
    if (session != null && identical(AuthStore.host, session)) {
      AuthStore.useHost(null);
      unawaited(RealtimeUpdates.instance.disconnect());
    }
    super.dispose();
  }

  void _useBaseUrl() {
    final url = widget.baseUrl.toString();
    // api paths start with a slash, so a trailing one would double it
    EventsApi.baseUrl = url.endsWith('/')
        ? url.substring(0, url.length - 1)
        : url;
  }

  Future<void> _bootstrapHostSession({bool switchAccount = false}) async {
    final session = widget._session;
    if (session == null) return;
    final attempt = ++_attempt;
    setState(() {
      _loading = true;
      _ready = false;
      _expired = false;
      _failure = null;
    });

    try {
      // clear needs the stores that init loads
      await initializeEventsFeature();
      if (switchAccount) {
        await AuthStore.clear();
        if (!mounted || attempt != _attempt) return;
        AuthStore.useHost(session);
      }
      if (!mounted || attempt != _attempt) return;
      // the saved events are there at once, the server is asked behind them
      if (AuthStore.restoreHost()) {
        setState(() {
          _ready = true;
          _loading = false;
        });
      }
      final known = (AuthStore.userId, AuthStore.role);
      final profile = await bootstrapSession();
      if (!mounted || attempt != _attempt) return;
      await AuthStore.saveHost(
        role: profile.role,
        firstName: profile.firstName,
        userId: profile.userId,
        isTelegramLinked: profile.telegramLinked,
      );
      if (!mounted || attempt != _attempt) return;
      setState(() {
        if (_ready && known != (AuthStore.userId, AuthStore.role)) _access++;
        _ready = true;
      });
    } on UnauthorizedException {
      if (!mounted || attempt != _attempt) return;
      _showExpired();
    } on NetworkException {
      if (!mounted || attempt != _attempt) return;
      setState(() => _failure = _StartupFailure.offline);
    } on ForbiddenException {
      if (!mounted || attempt != _attempt) return;
      setState(() {
        _ready = false;
        _failure = _StartupFailure.forbidden;
      });
    } catch (_) {
      if (!mounted || attempt != _attempt) return;
      setState(() => _failure = _StartupFailure.unavailable);
    } finally {
      if (mounted && attempt == _attempt) {
        setState(() => _loading = false);
      }
    }
  }

  void _onSessionExpired() {
    if (widget._session != null) _showExpired();
  }

  void _showExpired() {
    if (!mounted) return;
    setState(() {
      _expired = true;
      _ready = false;
      _loading = false;
      _failure = null;
    });
  }

  String? get _pendingEventToken {
    final token = widget.initialEventToken;
    return token == _handledEventToken ? null : token;
  }

  @override
  Widget build(BuildContext context) {
    // the builder reads strings only after the scope has set the locale
    return EventsStringsScope(child: Builder(builder: _buildContent));
  }

  Widget _buildContent(BuildContext context) {
    if (_ready && AuthStore.isLoggedIn) {
      return ValueListenableBuilder<int>(
        valueListenable: AuthStore.sessionChanges,
        builder: (context, _, _) => EventsHomeScreen(
          // one account never shows the lists of another, a link keeps the account
          key: ValueKey((
            AuthStore.host?.accountId ?? AuthStore.userId,
            _access,
          )),
          initialEventToken: _pendingEventToken,
          onInitialEventHandled: () =>
              setState(() => _handledEventToken = widget.initialEventToken),
          openLink: widget.openLink,
          accountAction: widget.accountAction,
          onDevelopmentRoleSwitch: widget.onDevelopmentRoleSwitch,
        ),
      );
    }
    if (_loading) {
      return const _FeatureStartupScreen.loading();
    }
    if (_expired) {
      return _FeatureStartupScreen(
        title: EventsL10n.current.sessionEndedTitle,
        message: EventsL10n.current.sessionEndedBody,
      );
    }
    final strings = EventsL10n.current;
    final failure = _failure;
    if (failure == null) {
      return _FeatureStartupScreen(
        title: strings.sessionRequiredTitle,
        message: strings.authenticationRequired,
      );
    }
    final (title, message) = switch (failure) {
      _StartupFailure.offline => (
        strings.networkUnavailableTitle,
        strings.networkUnavailable,
      ),
      _StartupFailure.forbidden => (
        strings.eventsAccessDeniedTitle,
        strings.eventsAccessDenied,
      ),
      _StartupFailure.unavailable => (
        strings.eventsUnavailableTitle,
        strings.startFailed,
      ),
    };
    return _FeatureStartupScreen(
      title: title,
      message: message,
      actionText: strings.retry,
      onAction: failure == _StartupFailure.forbidden
          ? null
          : _bootstrapHostSession,
    );
  }
}

class _FeatureStartupScreen extends StatelessWidget {
  const _FeatureStartupScreen({
    required String this.title,
    required String this.message,
    this.actionText,
    this.onAction,
  });

  const _FeatureStartupScreen.loading()
    : title = null,
      message = null,
      actionText = null,
      onAction = null;

  final String? title;
  final String? message;
  final String? actionText;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => NumerScrollPage(
    title: NumerFittedTitle(EventsL10n.current.events),
    slivers: [
      if (title == null)
        SliverToBoxAdapter(child: _homeToCome())
      else
        SliverFillRemaining(
          hasScrollBody: false,
          child: SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.all(NumerSpace.xl),
              child: _failure(context),
            ),
          ),
        ),
    ],
  );

  // the days are known, only the events are missing
  Widget _homeToCome() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      ExcludeSemantics(
        child: IgnorePointer(
          child: DayStrip(
            today: campusToday(),
            chosen: null,
            busy: const {},
            onChoose: (_) {},
          ),
        ),
      ),
      const EventListSkeleton.upcoming(),
    ],
  );

  Widget _failure(BuildContext context) => Column(
    mainAxisAlignment: MainAxisAlignment.center,
    spacing: NumerSpace.sm,
    children: [
      Text(
        title ?? '',
        textAlign: TextAlign.center,
        style: context.text.figureSmall,
      ),
      Text(
        message ?? '',
        textAlign: TextAlign.center,
        style: context.text.body,
      ),
      if (onAction != null)
        Padding(
          padding: const EdgeInsets.only(top: NumerSpace.lg),
          child: FilledButton(
            onPressed: onAction,
            child: Text(actionText ?? ''),
          ),
        ),
    ],
  );
}
