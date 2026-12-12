import 'dart:async';

import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/api_client.dart';
import '../../core/auth_store.dart';
import '../../core/event_reminders.dart';
import '../../core/exceptions.dart';
import '../../core/going_sync.dart';
import '../../l10n/events_strings.dart';
import '../shared/sheet_problem.dart';

typedef OpenTelegram = Future<bool> Function(Uri);

Future<void> showTelegramLinkSheet(
  BuildContext context, {
  required OpenTelegram open,
  required VoidCallback onChanged,
}) => showNumerFormSheet<void>(
  context,
  builder: (_) => EventsStringsScope(
    child: TelegramLinkSheet(open: open, onChanged: onChanged),
  ),
);

class TelegramLinkSheet extends StatefulWidget {
  const TelegramLinkSheet({
    super.key,
    required this.open,
    required this.onChanged,
  });

  final OpenTelegram open;

  // my events belong to another user now
  final VoidCallback onChanged;

  @override
  State<TelegramLinkSheet> createState() => _TelegramLinkSheetState();
}

class _TelegramLinkSheetState extends State<TelegramLinkSheet>
    with WidgetsBindingObserver {
  bool _isLinked = AuthStore.isTelegramLinked;
  bool _isBusy = false;
  int _lastCheck = 0;

  // the answer is shown at once and taken back when it does not arrive
  bool? _chosen;
  String? _failure;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_check());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  // the answer is given in the bot, so it is known only after coming back
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !_isBusy) unawaited(_check());
  }

  Future<void> _check() async {
    final check = ++_lastCheck;
    final host = AuthStore.host;
    try {
      final profile = await bootstrapSession();
      final isCurrent = AuthStore.host?.accountId == host?.accountId;
      if (!mounted || check != _lastCheck || !isCurrent) return;
      setState(() => _isLinked = profile.telegramLinked);
      if (profile.userId == AuthStore.userId &&
          profile.telegramLinked == AuthStore.isTelegramLinked) {
        return;
      }
      await AuthStore.saveHost(
        role: profile.role,
        firstName: profile.firstName,
        userId: profile.userId,
        isTelegramLinked: profile.telegramLinked,
      );
      unawaited(GoingSync.instance.sync());
      if (mounted) widget.onChanged();
    } on ApiException {
      return;
    }
  }

  Future<void> _run(Future<void> Function() work) async {
    // an answer from before the change would show the old state
    _lastCheck++;
    setState(() {
      _isBusy = true;
      _failure = null;
    });
    try {
      await work();
    } on ApiException catch (error) {
      if (mounted) setState(() => _failure = error.message);
    } finally {
      if (mounted) setState(() => _isBusy = false);
    }
  }

  Future<void> _link() => _run(() async {
    try {
      final isOpen = await widget.open(await requestTelegramLink());
      if (isOpen || !mounted) return;
      setState(() => _failure = EventsL10n.current.addToGroupFailed);
    } on ConflictException {
      await _check();
    }
  });

  Future<void> _remindInTelegram(bool isOn) async {
    setState(() {
      _chosen = isOn;
      _failure = null;
    });
    try {
      await GoingSync.instance.remindInTelegram(isOn);
    } on Exception {
      if (mounted) setState(() => _failure = EventsL10n.current.reminderFailed);
    } finally {
      if (mounted) setState(() => _chosen = null);
    }
  }

  Future<void> _unlink() async {
    final strings = EventsL10n.current;
    final isSure = await showNumerConfirm(
      context,
      title: strings.unlinkTelegramTitle,
      body: strings.unlinkTelegramBody,
      confirmLabel: strings.unlink,
      destructive: true,
    );
    if (!isSure || !mounted) return;
    await _run(() async {
      try {
        await unlinkTelegram();
      } on ApiException catch (error) {
        // a server from before unlinking knows the address but not the method
        if (error.statusCode != 404 && error.statusCode != 405) rethrow;
        if (mounted) setState(() => _failure = strings.unlinkUnavailable);
        return;
      }
      if (mounted) setState(() => _isLinked = false);
      await _check();
    });
  }

  @override
  Widget build(BuildContext context) => NumerSheetFrame(
    child: NumerStepMorph(
      child: Column(
        key: ValueKey(_isLinked),
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: _content(context),
      ),
    ),
  );

  List<Widget> _content(BuildContext context) {
    final strings = EventsL10n.current;
    return [
      NumerSheetBar(title: strings.telegram, hasBack: false),
      const SizedBox(height: NumerSpace.sm),
      Text(
        _isLinked ? strings.telegramIsLinked : strings.telegramLinkBody,
        textAlign: TextAlign.center,
        style: context.text.item.copyWith(fontWeight: FontWeight.w400),
      ),
      if (_isLinked && HostReminders.current != null) _reminders(context),
      if (_failure case final failure?) SheetProblem(failure),
      const SizedBox(height: NumerSpace.xl),
      FilledButton(
        style: _isLinked
            ? NumerTheme.destructive(Theme.of(context).colorScheme)
            : null,
        onPressed: _isBusy
            ? null
            : () => unawaited(_isLinked ? _unlink() : _link()),
        child: NumerButtonChild(
          label: _isLinked ? strings.unlink : strings.linkTelegram,
          loading: _isBusy,
          loadingHint: strings.loading,
        ),
      ),
    ];
  }

  Widget _reminders(BuildContext context) => ValueListenableBuilder<bool?>(
    valueListenable: GoingSync.instance.isTelegramReminding,
    builder: (context, isTelegram, _) {
      if (isTelegram == null) return const SizedBox.shrink();
      final strings = EventsL10n.current;
      final shown = _chosen ?? isTelegram;
      return Column(
        children: [
          const SizedBox(height: NumerSpace.xl),
          Text(strings.remindersFrom, style: context.text.item),
          Wrap(
            alignment: WrapAlignment.center,
            children: [
              for (final (label, isOn) in [
                (strings.numer, false),
                (strings.telegram, true),
              ])
                NumerWordChoice(
                  label: label,
                  isSelected: shown == isOn,
                  onTap: _isBusy || _chosen != null || shown == isOn
                      ? () {}
                      : () => unawaited(_remindInTelegram(isOn)),
                ),
            ],
          ),
        ],
      );
    },
  );
}
