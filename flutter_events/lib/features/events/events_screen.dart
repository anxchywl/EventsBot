import 'dart:async';

import 'package:numer_ui/compat.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:intl/intl.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../l10n/events_strings.dart';
import '../../models/category_model.dart';
import '../../models/event_model.dart';
import '../shared/calendar/app_calendar.dart';
import '../submit/submit_screen.dart';
import 'event_card.dart';
import 'event_detail_screen.dart';

part 'event_filters.dart';
part 'multi_select_sheet.dart';
part 'sort_sheet.dart';

// ── Sort options ──────────────────────────────────────────────────────────────

List<({String label, List<({String value, String label})> options})>
get _sortGroups => [
  (
    label: EventsL10n.current.sortByTime,
    options: [
      (value: 'time_asc', label: EventsL10n.current.sortNearestFirst),
      (value: 'time_desc', label: EventsL10n.current.sortFurthestFirst),
    ],
  ),
];

// ── Relevance ─────────────────────────────────────────────────────────────────

enum _Relevance { active, all, archived }

// ─────────────────────────────────────────────────────────────────────────────

String _sanitizeSearchInput(String input) {
  return input
      .trim()
      .replaceAll("'", "")
      .replaceAll('"', "")
      .replaceAll(';', "")
      .replaceAll('--', "")
      .replaceAll('/*', "")
      .replaceAll('*/', "");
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

class EventsScreen extends StatefulWidget {
  const EventsScreen({
    super.key,
    this.initialCalendarMode = false,
    this.initialEventToken,
    this.onInitialEventHandled,
    this.hostChrome = false,
  });

  final bool initialCalendarMode;
  final bool hostChrome;
  final String? initialEventToken;
  final VoidCallback? onInitialEventHandled;

  @override
  State<EventsScreen> createState() => _EventsScreenState();
}

class _EventsScreenState extends State<EventsScreen> {
  // Feature flag: the student-facing browse UX (global search, time-of-day /
  // category / organizer / location filters, favorites) belongs to the Telegram
  // Mini App and is hidden in the Flutter organizer app. The logic is kept intact
  // below so it can be re-enabled by flipping this flag. When false, only the
  // grouped, date-sorted event list renders and `_applyFilters` applies default
  // relevance/sort behaviour.
  bool get _browseUiEnabled => true;

  bool _loading = true;
  String? _error;
  late bool _calendarMode = widget.initialCalendarMode;
  DateTime _selectedCalendarDate = DateTime.now();

  // Bumped whenever a search should reposition the calendar. AppCalendar reads
  // its target date only in initState, so changing this nonce (used as its key)
  // remounts it onto [_selectedCalendarDate] — navigating to that month and
  // marking the matched day.
  int _calendarJumpNonce = 0;

  List<EventModel> _events = [];
  List<CategoryModel> _categories = [];

  // Derived option lists from loaded events
  List<String> _organizerOptions = [];
  List<String> _locationOptions = [];

  final _searchController = TextEditingController();
  String _search = '';

  bool _initialEventHandled = false;

  // Filters
  String _sort = 'time_asc';
  _Relevance _relevance = _Relevance.active;
  Set<String> _selectedCategories = {};
  Set<String> _selectedOrganizers = {};
  Set<String> _selectedLocations = {};

  List<({String date, List<EventModel> events})> _grouped = [];

  // Single source of truth for the active search + filter result, shared by the
  // list (grouped) and calendar views. Rebuilt by [_applyFilters].
  List<EventModel> _filteredEvents = [];

  @override
  void initState() {
    super.initState();
    // Render from cache instantly (survives restart); the spinner shows only
    // when nothing has been fetched yet this install.
    _adoptCache();
    _loading =
        EventCache.instance.peekApproved() == null &&
        EventCache.instance.peekPending() == null;
    EventCache.instance.addListener(_onCacheChanged);
    _refresh();
  }

  /// Pull the latest cached approved + pending events and categories into local
  /// state, rebuilding the derived option lists and grouped view.
  void _adoptCache() {
    final approved = EventCache.instance.peekApproved() ?? const [];
    final pending = EventCache.instance.peekPending() ?? const [];
    final categories = EventCache.instance.peekCategories();
    final events = [...approved, ...pending];
    _events = events;
    if (categories != null) _categories = categories;
    _organizerOptions = events.map((e) => e.organizerName).toSet().toList()
      ..sort();
    _locationOptions = events.map((e) => e.location).toSet().toList()..sort();
    _applyFilters();
  }

  void _onCacheChanged() {
    if (!mounted) return;
    setState(() {
      _adoptCache();
      _loading = false;
    });
    _refresh();
  }

  @override
  void dispose() {
    EventCache.instance.removeListener(_onCacheChanged);
    _searchController.dispose();
    super.dispose();
  }

  /// Revalidate approved + pending + categories. Each call is stale-while-
  /// revalidate: fresh cache entries skip the network. Cached content stays on
  /// screen if the fetch fails; the error state shows only when nothing is
  /// cached at all.
  Future<void> _refresh({bool force = false}) async {
    try {
      await Future.wait([
        EventCache.instance.approved(force: force),
        EventCache.instance.pending(force: force),
        EventCache.instance.categories(force: force),
      ]);
      if (!mounted) return;
      setState(() {
        _adoptCache();
        _loading = false;
        _error = null;
      });
      _openInitialEvent(reachedNetwork: true);
    } catch (e) {
      if (!mounted) return;
      final hasCache =
          EventCache.instance.peekApproved() != null ||
          EventCache.instance.peekPending() != null;
      setState(() {
        _loading = false;
        if (hasCache) {
          _adoptCache();
        } else {
          _error = e.toString();
        }
      });
      if (hasCache) _openInitialEvent(reachedNetwork: false);
    }
  }

  // a cached list without the event may be stale, so only the network may give up on it
  @override
  void didUpdateWidget(covariant EventsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.initialEventToken == oldWidget.initialEventToken) return;
    _initialEventHandled = false;
    if (widget.initialEventToken != null) unawaited(_refresh());
  }

  void _openInitialEvent({required bool reachedNetwork}) {
    final token = widget.initialEventToken;
    if (token == null || _initialEventHandled) return;
    final event = _events.where((e) => e.publicToken == token).firstOrNull;
    if (event == null && !reachedNetwork) return;
    _initialEventHandled = true;
    widget.onInitialEventHandled?.call();
    if (event == null) return;
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => EventDetailScreen(event: event)),
    );
  }

  void _applyFilters() {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final search = _sanitizeSearchInput(_search).toLowerCase();

    var filtered = _events.where((e) {
      if (search.isNotEmpty &&
          !e.title.toLowerCase().contains(search) &&
          !e.description.toLowerCase().contains(search) &&
          !e.organizerName.toLowerCase().contains(search) &&
          !e.category.toLowerCase().contains(search) &&
          !e.location.toLowerCase().contains(search)) {
        return false;
      }
      if (_selectedCategories.isNotEmpty &&
          !_selectedCategories.contains(e.category)) {
        return false;
      }
      if (_selectedOrganizers.isNotEmpty &&
          !_selectedOrganizers.contains(e.organizerName)) {
        return false;
      }
      if (_selectedLocations.isNotEmpty &&
          !_selectedLocations.contains(e.location)) {
        return false;
      }

      final date = _parseDate(e.eventDate);
      if (date != null) {
        final isPast = date.isBefore(today);
        if (_relevance == _Relevance.active && isPast) return false;
        if (_relevance == _Relevance.archived && !isPast) return false;
      }

      return true;
    }).toList();

    // Sort
    filtered.sort((a, b) {
      final ta = _eventTimestamp(a);
      final tb = _eventTimestamp(b);
      return _sort == 'time_desc' ? tb.compareTo(ta) : ta.compareTo(tb);
    });

    // Shared filtered set — both the calendar and the grouped list derive from
    // this, so there is a single filtering pass.
    _filteredEvents = filtered;

    // Group by date
    final groups = <String, List<EventModel>>{};
    for (final e in filtered) {
      groups.putIfAbsent(e.eventDate, () => []).add(e);
    }
    _grouped = groups.entries
        .map((en) => (date: en.key, events: en.value))
        .toList();
  }

  DateTime? _parseDate(String iso) {
    try {
      final p = iso.split('-');
      return DateTime(int.parse(p[0]), int.parse(p[1]), int.parse(p[2]));
    } catch (_) {
      return null;
    }
  }

  int? _parseHour(String time) {
    try {
      return int.parse(time.split(':')[0]);
    } catch (_) {
      return null;
    }
  }

  TimeOfDay? _parseTime(String time) {
    try {
      final p = time.split(':');
      return TimeOfDay(hour: int.parse(p[0]), minute: int.parse(p[1]));
    } catch (_) {
      return null;
    }
  }

  int _eventTimestamp(EventModel e) {
    try {
      final p = e.eventDate.split('-');
      final d = DateTime(
        int.parse(p[0]),
        int.parse(p[1]),
        int.parse(p[2]),
        _parseHour(e.eventTime) ?? 0,
      );
      return d.millisecondsSinceEpoch;
    } catch (_) {
      return 0;
    }
  }

  String _formatDateLabel(String iso) {
    final d = _parseDate(iso);
    return d != null
        ? DateFormat.yMMMMd(EventsL10n.current.localeName).format(d)
        : iso;
  }

  // ── Active filter count helpers ──────────────────────────────────────────

  bool get _anyFilterActive =>
      _search.trim().isNotEmpty ||
      _selectedCategories.isNotEmpty ||
      _selectedOrganizers.isNotEmpty ||
      _selectedLocations.isNotEmpty ||
      _relevance != _Relevance.active ||
      _sort != 'time_asc';

  void _clearAllFilters() {
    HapticFeedback.selectionClick();
    setState(() {
      _search = '';
      _searchController.clear();
      _selectedCategories = {};
      _selectedOrganizers = {};
      _selectedLocations = {};
      _relevance = _Relevance.active;
      _sort = 'time_asc';
      _applyFilters();
    });
  }

  String get _relevanceLabel {
    switch (_relevance) {
      case _Relevance.active:
        return EventsL10n.current.relevanceActive;
      case _Relevance.all:
        return EventsL10n.current.relevanceAll;
      case _Relevance.archived:
        return EventsL10n.current.archivedLabel;
    }
  }

  String get _sortLabel => _sort == 'time_desc'
      ? EventsL10n.current.sortFurthestFirst
      : EventsL10n.current.sortNearestFirst;

  String _multiLabel(Set<String> sel) {
    if (sel.isEmpty) return EventsL10n.current.relevanceAll;
    final first = (sel.toList()..sort()).first;
    return sel.length == 1 ? first : '$first +${sel.length - 1}';
  }

  // ── Bottom sheets ────────────────────────────────────────────────────────

  Future<void> _pickSort() async {
    HapticFeedback.selectionClick();
    await AppBottomSheet.show(
      context: context,
      title: EventsL10n.current.sorting,
      child: _SortSheet(
        current: _sort,
        onPick: (v) {
          setState(() {
            _sort = v;
            _applyFilters();
          });
        },
      ),
    );
  }

  Future<void> _pickRelevance() async {
    final result = await AppBottomSheet.showSelection<_Relevance>(
      context: context,
      title: EventsL10n.current.relevance,
      selectedValue: _relevance,
      options: [
        AppBottomSheetOption(
          title: EventsL10n.current.relevanceActive,
          value: _Relevance.active,
        ),
        AppBottomSheetOption(
          title: EventsL10n.current.relevanceAll,
          value: _Relevance.all,
        ),
        AppBottomSheetOption(
          title: EventsL10n.current.archivedLabel,
          value: _Relevance.archived,
        ),
      ],
    );
    if (result == null || !mounted) return;
    setState(() {
      _relevance = result;
      _applyFilters();
    });
  }

  Future<void> _pickCategories() async {
    final options = _categories.map((c) => c.name).toList();
    if (options.isEmpty) return;
    await _showMultiSelect(
      title: EventsL10n.current.categories,
      options: options,
      selected: _selectedCategories,
      onChanged: (v) => setState(() {
        _selectedCategories = v;
        _applyFilters();
      }),
      withSearch: true,
    );
  }

  Future<void> _pickOrganizers() async {
    if (_organizerOptions.isEmpty) return;
    await _showMultiSelect(
      title: EventsL10n.current.organizers,
      options: _organizerOptions,
      selected: _selectedOrganizers,
      onChanged: (v) => setState(() {
        _selectedOrganizers = v;
        _applyFilters();
      }),
      withSearch: true,
    );
  }

  Future<void> _pickLocations() async {
    if (_locationOptions.isEmpty) return;
    await _showMultiSelect(
      title: EventsL10n.current.locations,
      options: _locationOptions,
      selected: _selectedLocations,
      onChanged: (v) => setState(() {
        _selectedLocations = v;
        _applyFilters();
      }),
      withSearch: true,
    );
  }

  Future<void> _showMultiSelect({
    required String title,
    required List<String> options,
    required Set<String> selected,
    required ValueChanged<Set<String>> onChanged,
    required bool withSearch,
  }) {
    HapticFeedback.selectionClick();
    return showNumerFormSheet<void>(
      context,
      builder: (_) => EventsStringsScope(
        child: _MultiSelectSheet(
          title: title,
          options: options,
          selected: Set.from(selected),
          withSearch: withSearch,
          onChanged: onChanged,
        ),
      ),
    );
  }

  // ── Navigation ────────────────────────────────────────────────────────────

  Future<void> _openSubmit() async {
    final initialDate = _calendarMode ? _selectedCalendarDate : null;
    final submitted = await showNumerFormSheet<bool>(
      context,
      builder: (_) => EventsStringsScope(
        child: SubmitScreen(initialDate: initialDate, asSheet: true),
      ),
    );
    if (submitted == true) {
      await _refresh(force: true);
    }
  }

  Future<void> _openCalendarEvent(AppCalendarEvent event) async {
    final model = event.metadata;
    if (model is! EventModel) return;
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => EventDetailScreen(event: model)),
    );
    await _refresh(force: true);
  }

  /// Move the calendar to the first matching event so a search in calendar mode
  /// opens the right month and marks the day. No-op when nothing matches, so the
  /// calendar stays put on an empty search result.
  void _jumpCalendarToFirstMatch() {
    for (final e in _filteredEvents) {
      final date = _parseDate(e.eventDate);
      if (date != null) {
        _selectedCalendarDate = date;
        _calendarJumpNonce++;
        break;
      }
    }
  }

  List<AppCalendarEvent> _calendarEvents(List<EventModel> events) {
    final result = <AppCalendarEvent>[];
    for (final event in events) {
      final date = _parseDate(event.eventDate);
      if (date == null) continue;
      result.add(
        AppCalendarEvent(
          id: event.id.toString(),
          title: event.title,
          subtitle: event.location,
          date: date,
          time: _parseTime(event.eventTime),
          endTime: event.eventEndTime != null
              ? _parseTime(event.eventEndTime!)
              : null,
          muted: event.isPending,
          metadata: event,
        ),
      );
    }
    return result;
  }

  void _toggleCalendarMode() {
    HapticFeedback.selectionClick();
    setState(() => _calendarMode = !_calendarMode);
  }

  // ── Build ─────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      resizeToAvoidBottomInset: false,
      // ClampingScrollPhysics avoids the stretch overscroll indicator, which
      // throws a benign "Build scheduled during frame" assertion when it
      // interacts with NestedScrollView's inner/outer scroll coordination.
      body: ScrollConfiguration(
        behavior: ScrollConfiguration.of(
          context,
        ).copyWith(physics: const ClampingScrollPhysics()),
        child: NestedScrollView(
          headerSliverBuilder: (context2, _) => [
            if (widget.hostChrome)
              SliverToBoxAdapter(
                child: _HostModeRow(
                  calendar: _calendarMode,
                  onChanged: (calendar) {
                    if (calendar != _calendarMode) _toggleCalendarMode();
                  },
                ),
              )
            else
              AppSliverAppBar(
                title: _calendarMode
                    ? EventsL10n.current.eventsCalendar
                    : EventsL10n.current.events,
                leading: IconButton(
                  tooltip: _calendarMode
                      ? EventsL10n.current.events
                      : EventsL10n.current.calendar,
                  icon: AnimatedSwitcher(
                    duration: const Duration(milliseconds: 240),
                    transitionBuilder: (child, animation) {
                      return RotationTransition(
                        turns: Tween<double>(
                          begin: -0.18,
                          end: 0,
                        ).animate(animation),
                        child: ScaleTransition(scale: animation, child: child),
                      );
                    },
                    child: AppIcon(
                      _calendarMode
                          ? AppIcons.assignment
                          : AppIcons.calendarMonth,
                      key: ValueKey(_calendarMode),
                    ),
                  ),
                  onPressed: _toggleCalendarMode,
                ),
                actions: [
                  IconButton(
                    tooltip: EventsL10n.current.submitEvent,
                    icon: const AppIcon(AppIcons.add),
                    onPressed: _openSubmit,
                  ),
                ],
              ),
            if (_browseUiEnabled)
              SliverToBoxAdapter(child: _buildFilterStrip()),
          ],
          body: _buildBody(),
        ),
      ),
      floatingActionButton: widget.hostChrome
          ? NumerFab(
              icon: Icons.add,
              label: EventsL10n.current.submitEvent,
              onPressed: _openSubmit,
            )
          : null,
    );
  }

  Widget _buildBody() {
    if (_loading) {
      return const SingleChildScrollView(child: NumerSkeleton(rows: 4));
    }
    if (_error != null) {
      return CustomScrollView(
        slivers: [
          SliverFillRemaining(
            hasScrollBody: false,
            child: Center(
              child: Padding(
                padding: AppSpacing.screenPadding,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(_error!, textAlign: TextAlign.center),
                    const SizedBox(height: AppSpacing.df),
                    AppSecondaryButton(
                      width: double.infinity,
                      text: EventsL10n.current.retry,
                      onPressed: () => _refresh(force: true),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      );
    }

    return AnimatedSwitcher(
      duration: const Duration(milliseconds: 260),
      switchInCurve: Curves.easeOut,
      switchOutCurve: Curves.easeIn,
      child: _calendarMode
          ? _CalendarModeView(
              key: const ValueKey('calendar'),
              events: _calendarEvents(_filteredEvents),
              selectedDate: _selectedCalendarDate,
              jumpNonce: _calendarJumpNonce,
              onDateSelected: (date) {
                setState(() => _selectedCalendarDate = date);
              },
              onEventTap: _openCalendarEvent,
            )
          : _EventsListModeView(
              key: const ValueKey('events'),
              // formatted here so a language change updates the headers
              grouped: [
                for (final group in _grouped)
                  (label: _formatDateLabel(group.date), events: group.events),
              ],
            ),
    );
  }

  // calendar mode orders by date itself, so it has no sort row
  Widget _buildFilterStrip() {
    return _EventFilters(
      searchController: _searchController,
      onSearchChanged: (value) => setState(() {
        _search = value;
        _applyFilters();
        if (_calendarMode) _jumpCalendarToFirstMatch();
      }),
      rows: [
        if (!_calendarMode)
          (
            title: EventsL10n.current.sorting,
            value: _sortLabel,
            onTap: _pickSort,
          ),
        (
          title: EventsL10n.current.relevance,
          value: _relevanceLabel,
          onTap: _pickRelevance,
        ),
        (
          title: EventsL10n.current.categories,
          value: _multiLabel(_selectedCategories),
          onTap: _pickCategories,
        ),
        (
          title: EventsL10n.current.organizers,
          value: _multiLabel(_selectedOrganizers),
          onTap: _pickOrganizers,
        ),
        (
          title: EventsL10n.current.locations,
          value: _multiLabel(_selectedLocations),
          onTap: _pickLocations,
        ),
      ],
      onClearAll: _anyFilterActive ? _clearAllFilters : null,
    );
  }
}

// ── Sub-widgets ───────────────────────────────────────────────────────────────

class _EventsListModeView extends StatelessWidget {
  const _EventsListModeView({super.key, required this.grouped});

  final List<({String label, List<EventModel> events})> grouped;

  @override
  Widget build(BuildContext context) {
    final listSliver = grouped.isEmpty
        ? SliverFillRemaining(
            hasScrollBody: false,
            child: Center(
              child: Text(
                EventsL10n.current.nothingFound,
                style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                  color: AppColors.of(context).grey,
                ),
              ),
            ),
          )
        : SliverPadding(
            padding: const EdgeInsets.only(
              left: AppSpacing.df,
              right: AppSpacing.df,
              bottom: 108.0,
            ),
            sliver: SliverList(
              delegate: SliverChildBuilderDelegate(
                (context, index) {
                  int remaining = index;
                  for (final group in grouped) {
                    if (remaining == 0) {
                      return _DateHeader(label: group.label, first: index == 0);
                    }
                    remaining--;
                    if (remaining < group.events.length) {
                      final event = group.events[remaining];
                      return Padding(
                        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                        child: EventCard(
                          event: event,
                          mutedPending: event.isPending,
                          showCategory: false,
                          statusLabelOverride:
                              !AuthStore.isAdmin && event.isNeedsChanges
                              ? EventsL10n.current.pendingLabel
                              : null,
                          onTap: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => EventDetailScreen(event: event),
                            ),
                          ),
                        ),
                      );
                    }
                    remaining -= group.events.length;
                  }
                  return const SizedBox.shrink();
                },
                childCount: grouped.fold<int>(
                  0,
                  (sum, group) => sum + 1 + group.events.length,
                ),
              ),
            ),
          );

    return CustomScrollView(slivers: [listSliver]);
  }
}

class _CalendarModeView extends StatelessWidget {
  const _CalendarModeView({
    super.key,
    required this.events,
    required this.selectedDate,
    required this.jumpNonce,
    required this.onDateSelected,
    required this.onEventTap,
  });

  final List<AppCalendarEvent> events;
  final DateTime selectedDate;

  /// Incremented by the parent when a search should reposition the calendar.
  /// Used as the [AppCalendar] key so it remounts onto [selectedDate].
  final int jumpNonce;
  final ValueChanged<DateTime> onDateSelected;
  final ValueChanged<AppCalendarEvent> onEventTap;

  @override
  Widget build(BuildContext context) {
    return CustomScrollView(
      slivers: [
        SliverPadding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.df,
            AppSpacing.df,
            AppSpacing.df,
            AppSpacing.sm,
          ),
          sliver: SliverToBoxAdapter(
            child: AppCalendar(
              key: ValueKey(jumpNonce),
              events: events,
              initialDate: selectedDate,
              showEventList: true,
              showTodayButton: true,
              todayLabel: EventsL10n.current.today,
              todayButtonLabel: EventsL10n.current.today,
              onDateSelected: onDateSelected,
              onEventTap: onEventTap,
              emptyStateTitle: EventsL10n.current.noEventsForDay,
            ),
          ),
        ),
      ],
    );
  }
}

class _DateHeader extends StatelessWidget {
  const _DateHeader({required this.label, this.first = false});
  final String label;
  final bool first;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        top: first ? AppSpacing.sm : AppSpacing.df,
        bottom: AppSpacing.sm,
      ),
      child: Text(
        label,
        style: Theme.of(
          context,
        ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600),
      ),
    );
  }
}
