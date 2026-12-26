import 'dart:async';

import 'package:numer_ui/compat.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../shared/app_feedback.dart';
import '../shared/event_cover_image.dart';

part 'moderation_comment_sheet.dart';

Future<void> openModeration(BuildContext context, EventModel event) =>
    Navigator.of(context, rootNavigator: true).push(
      MaterialPageRoute<void>(
        builder: (_) =>
            EventsStringsScope(child: ModerationScreen(event: event)),
      ),
    );

class ModerationScreen extends StatefulWidget {
  const ModerationScreen({super.key, required this.event});

  final EventModel event;

  @override
  State<ModerationScreen> createState() => _ModerationScreenState();
}

class _ModerationScreenState extends State<ModerationScreen> {
  late EventModel _event = widget.event;
  bool _moderating = false;

  // Only coordinators (admins) moderate. The backend
  // (PATCH /api/flutter/events/{id}/status via require_flutter_admin) is the
  // authority; this gate just keeps the moderation bar out of an event
  // submitter's view of their own request.
  //
  // Admins retain full control from every reviewable state, including after an
  // event is approved or rejected — the available buttons adapt to the current
  // status (see [_moderationSection]).
  bool get _canModerate =>
      AuthStore.isAdmin &&
      (_event.status == 'pending' ||
          _event.status == 'needs_changes' ||
          _event.status == 'resubmitted' ||
          _event.status == 'approved' ||
          _event.status == 'rejected');

  @override
  void initState() {
    super.initState();
    // Share the canonical cached object so a status change patched by an SSE
    // event or a mutation elsewhere is reflected here without a manual refresh.
    EventCache.instance.seed(_event);
    EventCache.instance.addListener(_onCacheChanged);
    // Opened from a list; pull the freshest copy in the background (cache-first
    // for instant render, revalidated silently).
    unawaited(_refreshEvent());
  }

  @override
  void dispose() {
    EventCache.instance.removeListener(_onCacheChanged);
    super.dispose();
  }

  void _onCacheChanged() {
    if (!mounted) return;
    final updated = EventCache.instance.peekEvent(_event.id);
    if (updated != null && !identical(updated, _event)) {
      setState(() => _event = updated);
    }
  }

  Future<void> _refreshEvent() async {
    try {
      final updated = await EventCache.instance.event(_event.id, force: true);
      if (!mounted) return;
      setState(() => _event = updated);
    } catch (_) {
      // Offline / transient: keep the copy we were handed.
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final hasImage = _event.coverUrl != null;

    return Scaffold(
      backgroundColor: AppColors.of(context).background,
      body: ScrollConfiguration(
        behavior: ScrollConfiguration.of(
          context,
        ).copyWith(physics: const ClampingScrollPhysics()),
        child: NestedScrollView(
          headerSliverBuilder: (ctx, _) => [
            AppSliverAppBar(
              leading: IconButton(
                tooltip: MaterialLocalizations.of(context).backButtonTooltip,
                icon: AppIcon(
                  AppIcons.back,
                  color: AppColors.of(context).textPrimary,
                ),
                onPressed: () => Navigator.pop(context),
              ),
            ),
          ],
          body: ListView(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.df,
              0,
              AppSpacing.df,
              AppSpacing.xxl,
            ),
            children: [
              if (hasImage) ...[
                ClipRRect(
                  borderRadius: AppSpacing.borderRadiusDf,
                  child: AspectRatio(
                    aspectRatio: 16 / 10,
                    // Disk-cached and versioned by ?v=<poster_file_id>: served
                    // from disk on relaunch; a live replacement swaps _event for
                    // a copy with a new URL and re-downloads once.
                    child: EventCoverImage(url: _event.coverUrl),
                  ),
                ),
                const SizedBox(height: AppSpacing.lg),
              ],

              _titleCard(theme),
              const SizedBox(height: AppSpacing.lg),
              _factsCard(),
              if (_event.description.isNotEmpty)
                _section(EventsL10n.current.description, _event.description),
              if (AuthStore.isAdmin && _event.itEquipment?.isNotEmpty == true)
                _section(EventsL10n.current.itEquipment, _event.itEquipment!),
              if (AuthStore.isAdmin && _event.materials?.isNotEmpty == true)
                _section(EventsL10n.current.materials, _event.materials!),
              if (_event.registrationUrl?.isNotEmpty == true)
                _registrationCard(_event.registrationUrl!, theme),
              if (_canModerate)
                Padding(
                  padding: const EdgeInsets.only(top: AppSpacing.lg),
                  child: _moderationSection(),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _titleCard(ThemeData theme) {
    return AppCard(
      padding: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _event.title,
                  style: theme.textTheme.headlineMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    height: 1.2,
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
                Text(
                  _event.organizerName,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
          if (_event.status != 'approved' && _event.status != 'rejected')
            Container(
              padding: const EdgeInsets.symmetric(
                vertical: AppSpacing.md,
                horizontal: AppSpacing.lg,
              ),
              color: _event.statusColor(context).withValues(alpha: 0.12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          _event.statusLabel,
                          style: AppTextStyles.of(context).bodyMedium.copyWith(
                            color: _event.statusColor(context),
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                  ),
                  // Coordinator comment shown under any status that has one
                  // (approved / needs_changes / rejected), visible to the
                  // event submitter.
                  if (_event.moderationNote != null &&
                      _event.moderationNote!.trim().isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Text(
                      '${EventsL10n.current.coordinatorComment}: ${_event.moderationNote!}',
                      style: AppTextStyles.of(context).bodySmall.copyWith(
                        color: _event.statusColor(context),
                        fontSize: 13,
                      ),
                    ),
                  ],
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _factsCard() {
    return AppCard(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.df,
        vertical: AppSpacing.sm,
      ),
      child: Column(
        children: [
          _fact(
            AppIcons.calendar,
            '${formatIsoDate(_event.eventDate)} · ${_timeRange()}',
            iconColor: AppColors.of(context).blue,
            backgroundColor: AppColors.of(context).blueLight,
          ),
          _factDivider(),
          _fact(
            AppIcons.location,
            _event.location,
            iconColor: AppColors.of(context).primary,
            backgroundColor: AppColors.of(context).primaryLight,
          ),
          _factDivider(),
          _fact(
            AppIcons.users,
            categoryTitle(_event.category),
            iconColor: AppColors.of(context).primary,
            backgroundColor: AppColors.of(context).primaryLight,
          ),
        ],
      ),
    );
  }

  String _timeRange() => _event.eventEndTime != null
      ? '${_event.eventTime} – ${_event.eventEndTime}'
      : _event.eventTime;

  Widget _fact(
    AppIconData icon,
    String value, {
    Color? iconColor,
    Color? backgroundColor,
  }) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(
        vertical: AppSpacing.md,
        horizontal: AppSpacing.xs,
      ),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color:
                  backgroundColor ??
                  AppColors.of(context).primary.withValues(alpha: 0.08),
              borderRadius: AppSpacing.borderRadiusMd,
            ),
            child: AppIcon(
              icon,
              size: 22,
              color: iconColor ?? AppColors.of(context).primary,
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Text(
              value,
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _factDivider() =>
      Divider(height: 1, thickness: 1, color: AppColors.of(context).borderGrey);

  Widget _section(String title, String body, [AppIconData? icon]) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.lg),
      child: AppCard(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                if (icon != null) ...[
                  Container(
                    padding: const EdgeInsets.all(AppSpacing.sm),
                    decoration: BoxDecoration(
                      color: AppColors.of(context).fieldBackground,
                      borderRadius: AppSpacing.borderRadiusSm,
                    ),
                    child: AppIcon(
                      icon,
                      size: 18,
                      color: AppColors.of(context).textSecondary,
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                ],
                Text(
                  title,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: AppColors.of(context).textPrimary,
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              body,
              style: theme.textTheme.bodyLarge?.copyWith(
                height: 1.6,
                color: AppColors.of(
                  context,
                ).textPrimary.withValues(alpha: 0.85),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _registrationCard(String url, ThemeData theme) {
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.lg),
      child: AppCard(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              EventsL10n.current.registration,
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w600,
                color: AppColors.of(context).primary,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            GestureDetector(
              onTap: () => Clipboard.setData(ClipboardData(text: url)),
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.df,
                  vertical: AppSpacing.md,
                ),
                decoration: BoxDecoration(
                  color: AppColors.of(context).fieldBackground,
                  borderRadius: AppSpacing.borderRadiusDf,
                ),
                child: Text(
                  url,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: AppColors.of(context).primary,
                    decoration: TextDecoration.underline,
                    decorationColor: AppColors.of(context).primary,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _moderationSection() {
    const h = 42.0;
    const style = ButtonStyle(
      elevation: WidgetStatePropertyAll(0),
      padding: WidgetStatePropertyAll(EdgeInsets.symmetric(horizontal: 8)),
      shape: WidgetStatePropertyAll(
        RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(12)),
        ),
      ),
    );
    final labelStyle = AppTextStyles.of(
      context,
    ).labelLarge.copyWith(fontWeight: FontWeight.w600);

    // The button set always mirrors the current status so admins keep full,
    // symmetric control:
    //   approved            -> Edits + Reject
    //   rejected            -> Approve + Edits
    //   pending/needs/resub -> Approve + Edits + Reject
    // "Edits" (needs_changes) is reachable from every state.
    final showApprove = _event.status != 'approved';
    final showReject = _event.status != 'rejected';

    final approveButton = SizedBox(
      height: h,
      child: ElevatedButton(
        onPressed: _moderating ? null : _confirmApprove,
        style: style.copyWith(
          backgroundColor: WidgetStatePropertyAll(
            AppColors.of(context).success,
          ),
          foregroundColor: WidgetStatePropertyAll(AppColors.of(context).white),
        ),
        child: Text(EventsL10n.current.approve, style: labelStyle),
      ),
    );

    final editsButton = SizedBox(
      height: h,
      child: ElevatedButton(
        onPressed: _moderating ? null : _confirmRequestEdits,
        style: style.copyWith(
          backgroundColor: WidgetStatePropertyAll(
            AppColors.of(context).warning.withValues(alpha: 0.15),
          ),
          foregroundColor: WidgetStatePropertyAll(
            AppColors.of(context).textPrimary,
          ),
          overlayColor: WidgetStatePropertyAll(
            AppColors.of(context).warning.withValues(alpha: 0.15),
          ),
        ),
        child: Text(EventsL10n.current.edits, style: labelStyle),
      ),
    );

    final rejectButton = SizedBox(
      height: h,
      child: ElevatedButton(
        onPressed: _moderating ? null : _confirmReject,
        style: style.copyWith(
          backgroundColor: WidgetStatePropertyAll(
            AppColors.of(context).error.withValues(alpha: 0.10),
          ),
          foregroundColor: WidgetStatePropertyAll(AppColors.of(context).error),
          overlayColor: WidgetStatePropertyAll(
            AppColors.of(context).error.withValues(alpha: 0.10),
          ),
        ),
        child: Text(EventsL10n.current.reject, style: labelStyle),
      ),
    );

    final buttons = <Widget>[
      if (showApprove) approveButton,
      editsButton,
      if (showReject) rejectButton,
    ];

    return Row(
      children: [
        for (var i = 0; i < buttons.length; i++) ...[
          if (i > 0) const SizedBox(width: AppSpacing.sm),
          Expanded(child: buttons[i]),
        ],
      ],
    );
  }

  Future<void> _confirmApprove() async {
    await _moderateWithComment(
      status: 'approved',
      icon: AppIcons.check,
      iconColor: AppColors.of(context).success,
      title: EventsL10n.current.approveEventTitle,
      description: EventsL10n.current.approveEventDescription,
      actionText: EventsL10n.current.approve,
      commentRequired: false,
    );
  }

  Future<void> _confirmReject() async {
    await _moderateWithComment(
      status: 'rejected',
      icon: AppIcons.close,
      iconColor: AppColors.of(context).error,
      title: EventsL10n.current.rejectEventTitle,
      description: EventsL10n.current.rejectEventDescription,
      actionText: EventsL10n.current.reject,
      isDestructive: true,
      commentRequired: true,
    );
  }

  Future<void> _confirmRequestEdits() async {
    await _moderateWithComment(
      status: 'needs_changes',
      icon: AppIcons.edit,
      iconColor: AppColors.of(context).warning,
      title: EventsL10n.current.requestChangesTitle,
      description: EventsL10n.current.requestChangesDescription,
      actionText: EventsL10n.current.requestChanges,
      commentRequired: true,
    );
  }

  Future<void> _moderateWithComment({
    required String status,
    required AppIconData icon,
    required Color iconColor,
    required String title,
    required String description,
    required String actionText,
    required bool commentRequired,
    bool isDestructive = false,
  }) async {
    // the comment is about what is on the screen now
    final seenVersion = _event.version;
    final comment = await _promptComment(
      icon: icon,
      iconColor: iconColor,
      title: title,
      description: description,
      actionText: actionText,
      isDestructive: isDestructive,
      commentRequired: commentRequired,
    );
    if (comment == null) return;
    final normalizedComment = comment.trim();
    await _moderate(
      status,
      normalizedComment.isEmpty ? null : normalizedComment,
      seenVersion,
    );
  }

  Future<String?> _promptComment({
    required AppIconData icon,
    required Color iconColor,
    required String title,
    required String description,
    required String actionText,
    required bool isDestructive,
    required bool commentRequired,
  }) {
    return showNumerFormSheet<String>(
      context,
      builder: (_) => EventsStringsScope(
        child: _ModerationCommentSheet(
          icon: icon,
          iconColor: iconColor,
          title: title,
          description: description,
          actionText: actionText,
          isDestructive: isDestructive,
          commentRequired: commentRequired,
        ),
      ),
    );
  }

  Future<void> _moderate(
    String status,
    String? comment,
    String? seenVersion,
  ) async {
    setState(() => _moderating = true);
    try {
      final updated = await EventCache.instance.updateStatus(
        _event.id,
        status,
        comment,
        seenVersion: seenVersion,
      );
      if (!mounted) return;
      setState(() => _event = updated);
    } on ConflictException catch (e) {
      _showMessage(e.message);
      if (mounted) await _refreshEvent();
    } on ApiException catch (e) {
      _showMessage(e.message);
    } catch (_) {
      _showMessage(EventsL10n.current.somethingWentWrong);
    } finally {
      if (mounted) setState(() => _moderating = false);
    }
  }

  void _showMessage(String message) {
    if (!mounted) return;
    showEventFeedback(context, message);
  }
}

class _SheetActionRow extends StatelessWidget {
  const _SheetActionRow({
    required this.cancelColor,
    required this.cancelBackground,
    required this.actionColor,
    required this.actionText,
    required this.onCancel,
    required this.onAction,
  });

  final Color cancelColor;
  final Color cancelBackground;
  final Color actionColor;
  final String actionText;
  final VoidCallback onCancel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        GestureDetector(
          onTap: onCancel,
          child: Container(
            height: 42,
            padding: const EdgeInsets.symmetric(horizontal: 18),
            decoration: BoxDecoration(
              color: cancelBackground,
              borderRadius: AppSpacing.borderRadiusMd,
            ),
            alignment: Alignment.center,
            child: Text(
              EventsL10n.current.cancel,
              style: AppTextStyles.of(
                context,
              ).labelLarge.copyWith(color: cancelColor),
            ),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: GestureDetector(
            onTap: onAction,
            child: Container(
              height: 42,
              decoration: BoxDecoration(
                color: onAction == null
                    ? actionColor.withValues(alpha: 0.45)
                    : actionColor,
                borderRadius: AppSpacing.borderRadiusMd,
              ),
              alignment: Alignment.center,
              child: Text(
                actionText,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.of(context).button.copyWith(
                  color: AppColors.of(context).white,
                  fontSize: 15,
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}
