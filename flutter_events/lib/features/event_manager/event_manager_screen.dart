import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:numer_ui/compat.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/api_client.dart';
import '../../core/cache_store.dart';
import '../../core/exceptions.dart';
import '../../core/realtime_updates.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/analytics_model.dart';
import '../../models/category_model.dart';
import '../shared/app_feedback.dart';
import '../shared/stale_banner.dart';
import 'analytics_event_picker.dart';
import 'analytics_period.dart';
import 'analytics_period_picker.dart';
import 'analytics_ranking_sheet.dart';
import 'analytics_skeletons.dart';

part 'parts/analytics_panel.dart';
part 'parts/breakdowns.dart';
part 'parts/charts.dart';
part 'parts/engagement_body.dart';
part 'parts/filter_bar.dart';
part 'parts/moderation_body.dart';
part 'parts/ranked_list.dart';
part 'parts/reviews_sheet.dart';
part 'parts/stat_tiles.dart';
part 'parts/summary_body.dart';

/// Coordinator analytics dashboard.
///
/// Every number is computed by the backend (`/api/flutter/analytics/*`); this
/// screen only renders what it is given. Each panel loads, fails and retries
/// independently via [_AnalyticsPanel], so one bad query never blanks the whole
/// dashboard. Polling + realtime events bump [_refreshSignal], which each panel
/// watches to silently reload.
class EventManagerScreen extends StatefulWidget {
  const EventManagerScreen({super.key, required this.header});

  // scrolls away with the page
  final Widget header;

  @override
  State<EventManagerScreen> createState() => _EventManagerScreenState();
}

class _EventManagerScreenState extends State<EventManagerScreen> {
  // The fallback poll bypasses cache freshness (via AnalyticsCache.revalidate),
  // so it need not exceed CacheTtl.analytics; jitter spreads reconnect bursts.
  static const _pollBase = Duration(seconds: 30);
  static const _pollJitterMs = 10000;

  // Active filters. The period governs the "all events" view; a pinned event is
  // the stronger selector and shows that event's full history (the period is
  // remembered and reapplied when the event filter is cleared).
  AnalyticsPeriod _period = AnalyticsPeriod.defaultPeriod;
  AnalyticsEventOption? _selectedEvent;
  int? _categoryId;
  String? _categoryName;
  String? _organizer;

  // true while data is served from cache and the last revalidation failed
  // offline — drives the subtle stale banner, never a blocking error.
  final ValueNotifier<bool> _offline = ValueNotifier(false);
  // panels defer only the *visual* apply of a result while the user is actively
  // scrolling; the cache itself is always updated immediately.
  final ValueNotifier<bool> _scrolling = ValueNotifier(false);

  final _nestedKey = GlobalKey<NestedScrollViewState>();
  Timer? _pollTimer;
  StreamSubscription<RealtimeUpdate>? _updatesSub;

  bool get _eventPinned => _selectedEvent != null;

  // Only the untouched default view is persisted for offline use, keeping the
  // on-disk snapshot bounded (one value per panel, not per filter combination).
  bool get _isDefaultView =>
      !_eventPinned &&
      _categoryId == null &&
      _organizer == null &&
      _period.type == PeriodType.last30;

  // Filters compose (AND) server-side. A pinned event drops the other dimensions
  // (it is the strongest selector and shows that event's full history) so an
  // event created outside the current period still shows its analytics instead
  // of an empty — but never mixed — dataset.
  AnalyticsFilters get _filters => _eventPinned
      ? AnalyticsFilters(eventId: _selectedEvent!.id)
      : AnalyticsFilters(
          dateFrom: _period.dateFrom,
          dateTo: _period.dateTo,
          categoryId: _categoryId,
          organizer: _organizer,
        );

  int get _trendDays => _period.trendDays;

  String _reloadKeyFor(AnalyticsFilters filters) {
    return [
      filters.dateFrom ?? '',
      filters.dateTo ?? '',
      filters.categoryId?.toString() ?? '',
      filters.organizer ?? '',
      filters.status ?? '',
      filters.eventId?.toString() ?? '',
    ].join('|');
  }

  @override
  void initState() {
    super.initState();
    _schedulePoll();
    _updatesSub = RealtimeUpdates.instance.stream.listen(_handleRealtimeUpdate);
    unawaited(_prewarmFilterOptions());
  }

  String _organizerPickerCacheKey() =>
      'organizer-picker|${_period.dateFrom}|${_period.dateTo}|50';

  Future<List<AnalyticsOrganizer>> _organizerOptions() {
    return AnalyticsSelectionCache.instance.get(
      _organizerPickerCacheKey(),
      () => fetchAnalyticsOrganizers(
        AnalyticsFilters(dateFrom: _period.dateFrom, dateTo: _period.dateTo),
        limit: 50,
      ),
    );
  }

  Future<void> _prewarmFilterOptions() async {
    await Future.wait([
      _warm(() => EventCache.instance.categories()),
      _warm(preloadAnalyticsEventPicker),
      _warm(_organizerOptions),
    ]);
  }

  Future<void> _warm(Future<Object?> Function() load) async {
    try {
      await load();
    } catch (_) {
      // picker loading remains retryable when prewarming fails
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _updatesSub?.cancel();
    _offline.dispose();
    _scrolling.dispose();
    super.dispose();
  }

  // Fallback catch-up: revalidate every mounted panel on a jittered interval so
  // a reconnect burst never lands as a synchronized thundering herd, and
  // anything a coalesced realtime signal missed still converges to server state.
  void _schedulePoll() {
    final jitter = math.Random().nextInt(_pollJitterMs);
    _pollTimer = Timer(_pollBase + Duration(milliseconds: jitter), () {
      if (!mounted) return;
      AnalyticsCache.instance.bumpAll();
      _schedulePoll();
    });
  }

  void _handleRealtimeUpdate(RealtimeUpdate update) {
    switch (update.type) {
      case 'analytics_changed':
        // Coalesced hint: bump only the panels the reported metrics can move.
        final metrics = update.data['metrics'];
        if (metrics is List) {
          final tags = <String>{};
          for (final metric in metrics) {
            if (metric is String) tags.addAll(AnalyticsTags.forMetric(metric));
          }
          if (tags.isNotEmpty) AnalyticsCache.instance.bumpTags(tags);
        }
        break;
      case 'event_status_changed':
        AnalyticsCache.instance.bumpTags(AnalyticsTags.statusChange);
        break;
      case 'event_deleted':
        AnalyticsCache.instance.bumpTags(AnalyticsTags.all);
        break;
    }
  }

  bool _handleScrollNotification(ScrollNotification notification) {
    if (notification.depth != 0) return false;
    if (notification is ScrollStartNotification) {
      _scrolling.value = true;
    } else if (notification is ScrollEndNotification) {
      _scrolling.value = false;
    }
    return false;
  }

  // A panel finished revalidating: reflect whether it fell back to cached data
  // because the network was unreachable.
  void _onPanelResult(bool offline) {
    if (mounted) _offline.value = offline;
  }

  Future<void> _onPickPeriod() async {
    final result = await pickAnalyticsPeriod(context, current: _period);
    if (result == null || !mounted) return;
    setState(() => _period = result);
  }

  Future<void> _onPickEvent() async {
    final result = await pickAnalyticsEvent(
      context,
      selectedId: _selectedEvent?.id,
    );
    if (result == null || !mounted) return; // dismissed: keep current filter
    setState(() => _selectedEvent = result.event);
  }

  void _clearEvent() => setState(() => _selectedEvent = null);

  Future<void> _onPickCategory() async {
    List<CategoryModel> cats;
    try {
      cats = await EventCache.instance.categories();
    } catch (_) {
      _showLoadError();
      return;
    }
    if (!mounted) return;
    final choice = await showCappedSelection<int>(
      context: context,
      title: EventsL10n.current.category,
      selectedValue: _categoryId ?? 0,
      options: [
        SelectionOption(title: EventsL10n.current.allCategories, value: 0),
        for (final c in cats)
          SelectionOption(title: categoryTitle(c.name), value: c.id),
      ],
    );
    if (choice == null || !mounted) return; // dismissed: keep current
    setState(() {
      if (choice == 0) {
        _categoryId = null;
        _categoryName = null;
      } else {
        _categoryId = choice;
        _categoryName = cats.firstWhere((c) => c.id == choice).name;
      }
    });
  }

  Future<void> _onPickOrganizer() async {
    List<AnalyticsOrganizer> orgs;
    try {
      // reuse the ranked organizers list (bounded) as the picker source
      orgs = await _organizerOptions();
    } catch (_) {
      _showLoadError();
      return;
    }
    if (!mounted) return;
    final choice = await showCappedSelection<String>(
      context: context,
      title: EventsL10n.current.organizer,
      selectedValue: _organizer ?? '',
      options: [
        SelectionOption(title: EventsL10n.current.allOrganizers, value: ''),
        for (final o in orgs)
          SelectionOption(
            title: o.organizer,
            value: o.organizer,
            subtitle:
                '${EventsL10n.current.eventCount(o.eventsCreated)}, '
                '${EventsL10n.current.viewCount(o.views)}',
          ),
      ],
    );
    if (choice == null || !mounted) return;
    setState(() => _organizer = choice.isEmpty ? null : choice);
  }

  void _showLoadError() {
    if (!mounted) return;
    showEventFeedback(context, EventsL10n.current.failedToLoad);
  }

  // persist a panel's default-view snapshot only when no filter is active
  String? _persistId(String id) => _isDefaultView ? id : null;

  Widget _panel<T>({
    required String keyId,
    required String title,
    required String tag,
    required String cacheKey,
    required Future<T> Function() fetch,
    required Widget Function(T data) builder,
    required Object Function(T value) encode,
    T Function(Object json)? decode,
    String? persistKey,
    required Widget skeleton,
  }) {
    return _AnalyticsPanel<T>(
      key: ValueKey(keyId),
      title: title,
      tag: tag,
      cacheKey: cacheKey,
      fetch: fetch,
      builder: builder,
      encode: encode,
      decode: decode,
      persistKey: persistKey,
      scrollingListenable: _scrolling,
      onResult: _onPanelResult,
      centerTitle: true,
      skeleton: skeleton,
    );
  }

  @override
  Widget build(BuildContext context) {
    final filters = _filters;
    final reloadKey = _reloadKeyFor(filters);
    return NestedScrollView(
      key: _nestedKey,
      headerSliverBuilder: (ctx, _) => [widget.header],
      body: RefreshIndicator(
        onRefresh: () async => AnalyticsCache.instance.bumpAll(),
        child: NotificationListener<ScrollNotification>(
          onNotification: _handleScrollNotification,
          child: CustomScrollView(
            slivers: [
              SliverToBoxAdapter(
                child: ValueListenableBuilder<bool>(
                  valueListenable: _offline,
                  builder: (_, offline, _) =>
                      offline ? const StaleBanner() : const SizedBox.shrink(),
                ),
              ),
              SliverPadding(
                padding: EdgeInsets.fromLTRB(
                  AppSpacing.df,
                  AppSpacing.sm,
                  AppSpacing.df,
                  96.0,
                ),
                sliver: SliverList(
                  delegate: SliverChildListDelegate([
                    _FilterBar(
                      period: _period,
                      selectedEvent: _selectedEvent,
                      categoryName: _categoryName,
                      organizer: _organizer,
                      onPickPeriod: _onPickPeriod,
                      onPickEvent: _onPickEvent,
                      onClearEvent: _clearEvent,
                      onPickCategory: _onPickCategory,
                      onPickOrganizer: _onPickOrganizer,
                    ),

                    // Summary is portfolio-level (donut, weekly counts, totals). When a
                    // single event is pinned the engagement + ratings panels already
                    // cover all relevant data, so hide this panel to reduce noise.
                    if (!_eventPinned) ...[
                      const SizedBox(height: AppSpacing.lg),
                      _panel<AnalyticsSummary>(
                        keyId: 'summary',
                        title: EventsL10n.current.overview,
                        tag: AnalyticsTags.summary,
                        cacheKey: 'summary|$reloadKey',
                        fetch: () => fetchAnalyticsSummary(filters),
                        encode: (s) => s.toJson(),
                        decode: (j) => AnalyticsSummary.fromJson(
                          j as Map<String, dynamic>,
                        ),
                        persistKey: _persistId('summary'),
                        builder: (s) => _SummaryBody(summary: s),
                        skeleton: const SummarySkeleton(),
                      ),
                    ],
                    const SizedBox(height: AppSpacing.lg),
                    if (_eventPinned)
                      _panel<EventModerationDetail>(
                        keyId: 'modevent',
                        title: EventsL10n.current.moderationHealth,
                        tag: AnalyticsTags.moderation,
                        cacheKey: 'modevent|$reloadKey',
                        fetch: () =>
                            fetchEventModerationDetail(_selectedEvent!.id),
                        encode: (m) => m.toJson(),
                        builder: (m) => _EventModerationDetailBody(data: m),
                        skeleton: const ModerationHistorySkeleton(),
                      )
                    else
                      _panel<AnalyticsModeration>(
                        keyId: 'moderation',
                        title: EventsL10n.current.moderationHealth,
                        tag: AnalyticsTags.moderation,
                        cacheKey: 'moderation|$reloadKey',
                        fetch: () => fetchAnalyticsModeration(filters),
                        encode: (m) => m.toJson(),
                        decode: (j) => AnalyticsModeration.fromJson(
                          j as Map<String, dynamic>,
                        ),
                        persistKey: _persistId('moderation'),
                        builder: (m) =>
                            _ModerationBody(data: m, eventPinned: false),
                        skeleton: const ModerationSkeleton(),
                      ),
                    const SizedBox(height: AppSpacing.lg),
                    _panel<AnalyticsEngagement>(
                      keyId: 'engagement',
                      title: EventsL10n.current.engagement,
                      tag: AnalyticsTags.engagement,
                      cacheKey: 'engagement|$_trendDays|$reloadKey',
                      fetch: () => fetchAnalyticsEngagement(
                        filters,
                        trendDays: _trendDays,
                      ),
                      encode: (e) => e.toJson(),
                      decode: (j) => AnalyticsEngagement.fromJson(
                        j as Map<String, dynamic>,
                      ),
                      persistKey: _persistId('engagement'),
                      builder: (e) => _EngagementBody(data: e),
                      skeleton: const EngagementSkeleton(),
                    ),
                    // cross-event ranking is meaningless for a single pinned event
                    if (!_eventPinned) ...[
                      const SizedBox(height: AppSpacing.lg),
                      _panel<List<RankedEvent>>(
                        keyId: 'top_views',
                        title: EventsL10n.current.mostViewed,
                        tag: AnalyticsTags.ranking,
                        cacheKey: 'top|views|3|$reloadKey',
                        fetch: () => fetchAnalyticsTop(
                          filters,
                          metric: 'views',
                          limit: 3,
                        ),
                        encode: (rows) => [for (final r in rows) r.toJson()],
                        decode: (j) => [
                          for (final e in j as List)
                            RankedEvent.fromJson(e as Map<String, dynamic>),
                        ],
                        persistKey: _persistId('ranking_top_views'),
                        builder: (rows) =>
                            _TopViewedBody(rows: rows, filters: filters),
                        skeleton: const RankingSkeleton(),
                      ),
                    ],
                    const SizedBox(height: AppSpacing.lg),
                    _panel<AnalyticsRatings>(
                      keyId: 'ratings',
                      title: EventsL10n.current.ratings,
                      tag: AnalyticsTags.ratings,
                      cacheKey: 'ratings|3|$reloadKey',
                      fetch: () => fetchAnalyticsRatings(filters, topLimit: 3),
                      encode: (r) => r.toJson(),
                      decode: (j) =>
                          AnalyticsRatings.fromJson(j as Map<String, dynamic>),
                      persistKey: _persistId('ratings'),
                      builder: (r) => _RatingsBody(
                        data: r,
                        filters: filters,
                        showRankings: !_eventPinned,
                        eventId: _eventPinned ? _selectedEvent!.id : null,
                      ),
                      skeleton: RatingsSkeleton(hasRanking: !_eventPinned),
                    ),
                    // per-category / per-organizer breakdowns are cross-event and hidden
                    // while a single event is pinned
                    if (!_eventPinned) ...[
                      const SizedBox(height: AppSpacing.lg),
                      _panel<List<AnalyticsCategory>>(
                        keyId: 'categories',
                        title: EventsL10n.current.categories,
                        tag: AnalyticsTags.categories,
                        cacheKey: 'categories|$reloadKey',
                        fetch: () => fetchAnalyticsCategories(filters),
                        encode: (rows) => [for (final c in rows) c.toJson()],
                        decode: (j) => [
                          for (final e in j as List)
                            AnalyticsCategory.fromJson(
                              e as Map<String, dynamic>,
                            ),
                        ],
                        persistKey: _persistId('categories'),
                        builder: (rows) => _CategoriesBody(rows: rows),
                        skeleton: const BreakdownSkeleton(),
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      _panel<List<AnalyticsOrganizer>>(
                        keyId: 'organizers',
                        title: EventsL10n.current.organizers,
                        tag: AnalyticsTags.organizers,
                        cacheKey: 'organizers|3|$reloadKey',
                        fetch: () =>
                            fetchAnalyticsOrganizers(filters, limit: 3),
                        encode: (rows) => [for (final o in rows) o.toJson()],
                        decode: (j) => [
                          for (final e in j as List)
                            AnalyticsOrganizer.fromJson(
                              e as Map<String, dynamic>,
                            ),
                        ],
                        persistKey: _persistId('organizers'),
                        builder: (rows) =>
                            _OrganizersBody(rows: rows, filters: filters),
                        skeleton: const BreakdownSkeleton(),
                      ),
                    ],
                    const SizedBox.shrink(),
                  ]),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ── Filter bar: period selector + event picker ───────────────────────────────
