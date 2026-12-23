import 'dart:async';

import 'package:numer_ui/compat.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/api_client.dart';
import '../../core/cache_store.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/analytics_model.dart';
import 'analytics_skeletons.dart';

const _waitingEvents = 6;

/// Result of the event-picker sheet. A null [event] means "All events" (clear
/// the event filter); a non-null selection scopes analytics to that event.
class EventPickerResult {
  final AnalyticsEventOption? event;
  const EventPickerResult(this.event);
}

const int _eventPickerPageSize = 20;
const String _searchFieldId = 'search';

String _eventPickerCacheKey(String query, int offset) =>
    'event-picker|${query.trim().toLowerCase()}|$_eventPickerPageSize|$offset';

Future<void> preloadAnalyticsEventPicker() async {
  await AnalyticsSelectionCache.instance.get<List<AnalyticsEventOption>>(
    _eventPickerCacheKey('', 0),
    () => fetchAnalyticsEvents(limit: _eventPickerPageSize, offset: 0),
  );
}

/// Opens the searchable, lazily-paginated event picker as a bottom sheet.
/// Returns null if dismissed without a choice (preserving the current filter).
Future<EventPickerResult?> pickAnalyticsEvent(
  BuildContext context, {
  int? selectedId,
}) {
  return showNumerFormSheet<EventPickerResult>(
    context,
    builder: (_) =>
        EventsStringsScope(child: _EventPickerSheet(selectedId: selectedId)),
  );
}

Color statusColor(BuildContext context, String status) {
  switch (status) {
    case 'approved':
      return AppColors.of(context).success;
    case 'pending':
    case 'resubmitted':
    case 'needs_changes':
      return AppColors.of(context).orange;
    case 'rejected':
      return AppColors.of(context).error;
    default: // archived / cancelled
      return AppColors.of(context).grey;
  }
}

class _EventPickerSheet extends StatefulWidget {
  const _EventPickerSheet({this.selectedId});

  final int? selectedId;

  @override
  State<_EventPickerSheet> createState() => _EventPickerSheetState();
}

class _EventPickerSheetState extends State<_EventPickerSheet> {
  static const _pageSize = _eventPickerPageSize;

  final ScrollController _scroll = ScrollController();
  final TextEditingController _searchCtrl = TextEditingController();
  late final NumerSheetFocusMode _focus;
  Timer? _debounce;

  List<AnalyticsEventOption> _items = [];
  String _query = '';
  bool _loading = true;
  bool _loadingMore = false;
  bool _hasMore = true;
  Object? _error;
  int _requestId = 0;
  bool _centeredSelected = false;

  final GlobalKey _selectedKey = GlobalKey();

  @override
  void initState() {
    super.initState();
    _scroll.addListener(_onScroll);
    _focus = NumerSheetFocusMode();
    final cached = AnalyticsSelectionCache.instance
        .peekFresh<List<AnalyticsEventOption>>(_eventPickerCacheKey('', 0));
    if (cached != null) {
      _items = cached;
      _hasMore = cached.length == _pageSize;
      _loading = false;
    }
    _reload();
  }

  Future<List<AnalyticsEventOption>> _fetchPage(int offset) {
    return AnalyticsSelectionCache.instance.get(
      _eventPickerCacheKey(_query, offset),
      () => fetchAnalyticsEvents(
        search: _query,
        limit: _pageSize,
        offset: offset,
      ),
    );
  }

  void _prefetchNextPage() {
    if (!_hasMore) return;
    unawaited(
      _fetchPage(
        _items.length,
      ).catchError((_) => const <AnalyticsEventOption>[]),
    );
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _scroll.dispose();
    _searchCtrl.dispose();
    _focus.dispose();
    super.dispose();
  }

  /// Mirrors _buildFocusAnim from submit_screen: collapses [child] to zero
  /// height when [isVisible] is false, using the same curve + durations.
  void _onSearchChanged(String value) {
    // debounce keystrokes so we don't fire a request per character
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 300), () {
      if (value.trim() == _query) return;
      _query = value.trim();
      _reload();
    });
  }

  void _onScroll() {
    if (_scroll.position.pixels >= _scroll.position.maxScrollExtent - 240) {
      _loadMore();
    }
  }

  Future<void> _reload() async {
    final requestId = ++_requestId;
    final cached = AnalyticsSelectionCache.instance
        .peekFresh<List<AnalyticsEventOption>>(_eventPickerCacheKey(_query, 0));
    setState(() {
      if (cached != null) {
        _items = cached;
        _hasMore = cached.length == _pageSize;
      }
      _loading = cached == null;
      _error = null;
    });
    try {
      final page = await _fetchPage(0);
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _items = page;
        _hasMore = page.length == _pageSize;
        _loading = false;
      });
      _prefetchNextPage();
      _centerSelectedEvent(requestId);
    } catch (e) {
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _error = e;
        _loading = false;
      });
    }
  }

  Future<void> _loadMore() async {
    if (_loadingMore || _loading || !_hasMore) return;
    final requestId = _requestId;
    setState(() => _loadingMore = true);
    try {
      final page = await _fetchPage(_items.length);
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _items = [..._items, ...page];
        _hasMore = page.length == _pageSize;
        _loadingMore = false;
      });
      _prefetchNextPage();
    } catch (_) {
      if (!mounted) return;
      setState(() => _loadingMore = false);
    }
  }

  Future<void> _centerSelectedEvent(int requestId) async {
    if (_centeredSelected || widget.selectedId == null || _query.isNotEmpty) {
      return;
    }
    _centeredSelected = true;
    while (mounted &&
        requestId == _requestId &&
        _hasMore &&
        !_items.any((event) => event.id == widget.selectedId)) {
      final page = await _fetchPage(_items.length);
      if (!mounted || requestId != _requestId) return;
      setState(() {
        _items = [..._items, ...page];
        _hasMore = page.length == _pageSize;
      });
      if (page.isEmpty) break;
    }
    if (!mounted || requestId != _requestId) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final ctx = _selectedKey.currentContext;
      if (ctx == null || !ctx.mounted) return;
      Scrollable.ensureVisible(
        ctx,
        alignment: 0.5,
        duration: const Duration(milliseconds: 350),
        curve: Curves.easeOutCubic,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    final mq = MediaQuery.of(context);
    final keyboard = mq.viewInsets.bottom;
    return ConstrainedBox(
      constraints: BoxConstraints(
        maxHeight: (mq.size.height - keyboard) * 0.8 + keyboard,
      ),
      child: NumerSheetBody(
        title: EventsL10n.current.selectEvent,
        focusMode: _focus,
        doneLabel: EventsL10n.current.done,
        builder: _buildContent,
      ),
    );
  }

  Widget _buildContent(BuildContext context) {
    final mq = MediaQuery.of(context);
    final keyboard = mq.viewInsets.bottom;
    // the matches stay while typing, so the list shrinks to the room left
    final maxListHeight = keyboard > 0
        ? (mq.size.height - keyboard) * 0.4
        : mq.size.height * 0.65;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        GlobalSearchBar(
          controller: _searchCtrl,
          focusNode: _focus.nodeFor(_searchFieldId),
          maxLength: 100,
          hint: EventsL10n.current.searchEvents,
          clearTooltip: EventsL10n.current.clearSearch,
          autofocus: false,
          inputFormatters: [SanitizingFormatter()],
          onChanged: _onSearchChanged,
          onSubmitted: (_) => _focus.release(),
          onClear: () {
            _query = '';
            _reload();
          },
        ),
        const SizedBox(height: AppSpacing.sm),
        ConstrainedBox(
          constraints: BoxConstraints(maxHeight: maxListHeight),
          child: _buildList(),
        ),
      ],
    );
  }

  Widget _buildList() {
    if (_loading) {
      return ListView(
        shrinkWrap: true,
        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
        children: [
          _AllEventsTile(
            selected: widget.selectedId == null,
            onTap: () =>
                Navigator.of(context).pop(const EventPickerResult(null)),
          ),
          for (var row = 0; row < _waitingEvents; row++)
            const EventOptionSkeleton(),
        ],
      );
    }
    if (_error != null) {
      return Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(EventsL10n.current.failedToLoad),
            const SizedBox(height: AppSpacing.md),
            AppSecondaryButton(
              width: double.infinity,
              text: EventsL10n.current.retry,
              onPressed: _reload,
            ),
          ],
        ),
      );
    }

    return ListView.builder(
      controller: _scroll,
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.md,
        0,
        AppSpacing.md,
        AppSpacing.xl,
      ),
      itemCount: 1 + (_items.isEmpty ? 1 : _items.length) + (_hasMore ? 1 : 0),
      itemBuilder: (context, index) {
        // row 0 is always the "All events" reset option
        if (index == 0) {
          return _AllEventsTile(
            selected: widget.selectedId == null,
            onTap: () =>
                Navigator.of(context).pop(const EventPickerResult(null)),
          );
        }
        if (_items.isEmpty) {
          return Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Center(
              child: Text(
                EventsL10n.current.noEventsFound,
                style: AppTextStyles.of(
                  context,
                ).bodyMedium.copyWith(color: AppColors.of(context).grey),
              ),
            ),
          );
        }
        final itemIndex = index - 1;
        if (itemIndex >= _items.length) {
          // trailing loader while the next page streams in
          return const EventOptionSkeleton();
        }
        final event = _items[itemIndex];
        final isSelected = event.id == widget.selectedId;
        return _EventTile(
          key: isSelected ? _selectedKey : null,
          event: event,
          selected: isSelected,
          onTap: () => Navigator.of(context).pop(EventPickerResult(event)),
        );
      },
    );
  }
}

class _AllEventsTile extends StatelessWidget {
  const _AllEventsTile({required this.selected, required this.onTap});

  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
      title: Text(
        EventsL10n.current.allEvents,
        style: AppTextStyles.of(
          context,
        ).bodyLarge.copyWith(fontWeight: FontWeight.w700),
      ),
      trailing: selected
          ? Icon(Icons.check, color: AppColors.of(context).primary)
          : null,
      onTap: onTap,
    );
  }
}

class _EventTile extends StatelessWidget {
  const _EventTile({
    super.key,
    required this.event,
    required this.selected,
    required this.onTap,
  });

  final AnalyticsEventOption event;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
      title: Text(
        event.title,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: AppTextStyles.of(
          context,
        ).bodyLarge.copyWith(fontWeight: FontWeight.w600),
      ),
      subtitle: Text(
        '${categoryTitle(event.category)} · ${formatIsoDate(event.eventDate)}',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: AppTextStyles.of(
          context,
        ).bodySmall.copyWith(color: AppColors.of(context).grey),
      ),
      trailing: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: 3,
        ),
        decoration: BoxDecoration(
          color: statusColor(context, event.status).withValues(alpha: 0.14),
          borderRadius: BorderRadius.circular(999),
        ),
        child: Text(
          event.status,
          style: AppTextStyles.of(context).bodySmall.copyWith(
            color: statusColor(context, event.status),
            fontWeight: FontWeight.w700,
          ),
        ),
      ),
      selected: selected,
      onTap: onTap,
    );
  }
}

class SanitizingFormatter extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) {
    String text = newValue.text;
    if (text.startsWith(' ')) {
      text = text.trimLeft();
    }
    text = text.replaceAll(RegExp(r'\s{2,}'), ' ');
    text = text
        .replaceAll("'", "")
        .replaceAll('"', "")
        .replaceAll(';', "")
        .replaceAll('--', "")
        .replaceAll('/*', "")
        .replaceAll('*/', "");

    int selectionIndex =
        newValue.selection.end - (newValue.text.length - text.length);
    if (selectionIndex < 0) selectionIndex = 0;
    if (selectionIndex > text.length) selectionIndex = text.length;

    return TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: selectionIndex),
    );
  }
}
