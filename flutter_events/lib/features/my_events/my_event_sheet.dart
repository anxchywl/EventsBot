import 'dart:async';

import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../events/event_details.dart';
import '../events/moderation_screen.dart';
import '../shared/sheet_problem.dart';
import '../submit/event_form_sheet.dart';
import 'owner_analytics_screen.dart';

Future<void> showMyEventSheet(BuildContext context, EventModel event) =>
    showNumerFormSheet<void>(
      context,
      builder: (_) => EventsStringsScope(child: MyEventSheet(event: event)),
    );

// one of my events, turns into its form when it is edited
class MyEventSheet extends StatefulWidget {
  const MyEventSheet({super.key, required this.event});

  final EventModel event;

  @override
  State<MyEventSheet> createState() => _MyEventSheetState();
}

class _MyEventSheetState extends State<MyEventSheet> {
  bool _isEditing = false;
  bool _isDeleting = false;
  String? _failure;

  @override
  void initState() {
    super.initState();
    EventCache.instance.seed(widget.event);
    unawaited(_refresh());
  }

  Future<void> _refresh() async {
    final id = widget.event.id;
    for (final ask in [
      () => EventCache.instance.event(id, force: true),
      () => EventCache.instance.refreshEditOf(id),
    ]) {
      try {
        await ask();
      } on ApiException {
        continue;
      }
    }
  }

  // an event people can see leaves them first, then it is deleted
  Future<void> _delete(EventModel event) async {
    final strings = EventsL10n.current;
    final isSure = await showNumerConfirm(
      context,
      title: strings.deleteEventTitle,
      body: event.isApproved ? strings.deletePublishedBody : null,
      confirmLabel: strings.deleteAction,
      destructive: true,
    );
    if (!isSure || !mounted) return;
    setState(() {
      _isDeleting = true;
      _failure = null;
    });
    try {
      if (event.canCreatorCancel) await EventCache.instance.cancel(event.id);
      await EventCache.instance.delete(event.id);
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _isDeleting = false;
        _failure = error.message;
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: EventCache.instance,
    builder: (context, _) {
      final event =
          EventCache.instance.peekEvent(widget.event.id) ?? widget.event;
      return NumerStepMorph(
        child: _isEditing
            ? EventFormSheet(
                key: const ValueKey(true),
                // a second edit starts from the first, or it would replace it
                editing: EventCache.instance.peekEditOf(event.id) ?? event,
                onBack: () => setState(() => _isEditing = false),
              )
            : PopScope(
                key: const ValueKey(false),
                canPop: !_isDeleting,
                child: NumerSheetFrame(child: _summary(context, event)),
              ),
      );
    },
  );

  Widget _summary(BuildContext context, EventModel event) {
    final strings = EventsL10n.current;
    final note = event.moderationNote;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        NumerSheetBar(
          title: event.title,
          hasBack: false,
          actions: _actions(event),
        ),
        const SizedBox(height: NumerSpace.sm),
        EventDetails(
          event: event,
          children: [
            const SizedBox(height: NumerSpace.md),
            NumerStatusLabel(event.statusLabel, tone: event.statusTone),
            if (note != null && note.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: NumerSpace.md),
                child: Text(
                  note,
                  style: context.text.item.copyWith(
                    fontWeight: FontWeight.w400,
                  ),
                ),
              ),
          ],
        ),
        if (_failure case final failure?) SheetProblem(failure),
        if (event.isApproved && !AuthStore.isAdmin)
          Padding(
            padding: const EdgeInsets.only(top: NumerSpace.xl),
            child: FilledButton(
              onPressed: () => openOwnerAnalytics(context, event),
              child: Text(strings.analytics),
            ),
          ),
      ],
    );
  }

  // the server lets coordinators decide instead of editing their own
  List<NumerSheetBarAction> _actions(EventModel event) {
    final strings = EventsL10n.current;
    if (AuthStore.isAdmin) {
      return [
        NumerSheetBarAction(
          icon: Icons.fact_check_outlined,
          tooltip: strings.reviewEvent,
          onPressed: () => openModeration(context, event),
        ),
      ];
    }
    return [
      if (event.isNeedsChanges || event.isApproved)
        NumerSheetBarAction(
          icon: Icons.edit_outlined,
          tooltip: strings.editEvent,
          onPressed: _isDeleting
              ? null
              : () => setState(() => _isEditing = true),
        ),
      if (event.canCreatorCancel || event.canCreatorDelete)
        NumerSheetBarAction(
          icon: Icons.delete_outline_rounded,
          tooltip: strings.deleteEvent,
          isDestructive: true,
          isLoading: _isDeleting,
          loadingHint: strings.loading,
          onPressed: () => unawaited(_delete(event)),
        ),
    ];
  }
}
