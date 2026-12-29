import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../core/campus_time.dart';
import '../../core/event_reminders.dart';
import '../../core/event_news.dart';
import '../../core/exceptions.dart';
import '../../core/realtime_updates.dart';
import '../../core/watching.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../coordinator/coordinator_dashboard_screen.dart';
import '../event_manager/event_manager_screen.dart';
import '../events/event_going.dart';
import '../events/event_sheet.dart';
import '../my_events/my_event_sheet.dart';
import '../my_events/telegram_link_sheet.dart';
import '../submit/event_form_sheet.dart';
import 'day_strip.dart';
import 'event_feed.dart';
import 'event_list_skeleton.dart';
import 'event_lists.dart';
import 'event_search.dart';
import 'going_action.dart';
import 'news_dot.dart';
import 'title_menu.dart';

part 'events_home_content.dart';

// a page opened over this one is no reason to leave the live connection
const _goneAfter = Duration(minutes: 1);
const _roleTaps = 5;

enum _Section { upcoming, past, mine, requests, analytics }

// every list of the module behind one title
class EventsHomeScreen extends StatefulWidget {
  const EventsHomeScreen({
    super.key,
    this.sampleEvents,
    this.initialEventToken,
    this.onInitialEventHandled,
    this.openLink,
    this.accountAction,
    this.onDevelopmentRoleSwitch,
  });

  final List<EventModel>? sampleEvents;
  final String? initialEventToken;
  final VoidCallback? onInitialEventHandled;
  final Future<bool> Function(Uri)? openLink;

  // of the host, stands in the header of my events instead of the telegram link
  final Widget? accountAction;
  final Future<void> Function()? onDevelopmentRoleSwitch;

  @override
  State<EventsHomeScreen> createState() => _EventsHomeScreenState();
}

class _EventsHomeScreenState extends State<EventsHomeScreen>
    with Watching<EventsHomeScreen> {
  late final EventFeed _approved;
  late final EventFeed _mine;
  final _sampleGoing = <int>{};

  bool get _isSample => widget.sampleEvents != null;

  @override
  bool get watchesChanges => !_isSample;

  // nobody asks for the past ones before they are shown
  EventFeed? _past;
  final _searchText = TextEditingController();
  final _searchFocus = FocusNode();
  final _title = GlobalKey();
  Timer? _leaving;
  bool _isGone = false;
  Set<_Section> _news = const {};
  _Section _section = _Section.upcoming;
  DateTime? _day;
  bool _isSearching = false;
  bool _onlyGoing = false;
  bool _isMenuOpen = false;
  String? _category;
  List<String> _categories = const [];
  bool _isOpening = false;
  int _roleTapCount = 0;

  @override
  void initState() {
    super.initState();
    _approved = _isSample
        ? EventFeed.memory(() => widget.sampleEvents!)
        : EventFeed.approved();
    _mine = _isSample ? EventFeed.memory(() => const []) : EventFeed.mine();
    if (_isSample) return;
    EventCache.instance.attachRealtime();
    _approved.addListener(_openInitialEvent);
    RealtimeUpdates.instance.resume();
    EventCache.instance.addListener(_lookForNews);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) unawaited(_start());
    });
  }

  // a host that keeps the feature open hands over the next event this way
  @override
  void didUpdateWidget(EventsHomeScreen old) {
    super.didUpdateWidget(old);
    if (_isSample) {
      if (widget.sampleEvents != old.sampleEvents) {
        unawaited(_approved.refresh());
      }
      return;
    }
    final token = widget.initialEventToken;
    if (token != null && token != old.initialEventToken) unawaited(_start());
  }

  @override
  void dispose() {
    _leaving?.cancel();
    if (!_isSample) EventCache.instance.removeListener(_lookForNews);
    _past?.dispose();
    _approved.dispose();
    _mine.dispose();
    _searchText.dispose();
    _searchFocus.dispose();
    super.dispose();
  }

  @override
  void onWatch() {
    unawaited(_refresh());
    // a decision about an own event arrives by itself, a new request does not
    if (AuthStore.isAdmin) unawaited(_askForNews());
  }

  @override
  void onWatchingChanged(bool isWatching) {
    _leaving?.cancel();
    if (!isWatching) {
      if (!isAwake) return _leave();
      _leaving = Timer(_goneAfter, _leave);
    } else if (_isGone) {
      _isGone = false;
      RealtimeUpdates.instance.resume();
      unawaited(_refresh(force: true));
    }
  }

  void _leave() {
    _isGone = true;
    unawaited(RealtimeUpdates.instance.pause());
  }

  // both lists are asked for quietly, they only matter for the mark
  Future<void> _askForNews() async {
    try {
      await EventCache.instance.my();
      await EventCache.instance.pending();
    } on Exception {
      return;
    }
    _lookForNews();
  }

  void _lookForNews() {
    if (!mounted || _isSample) return;
    final mine = EventCache.instance.peekMy();
    final requests = EventCache.instance.peekPending();
    if (_section == _Section.mine) EventNews.markMine(mine);
    if (_section == _Section.requests) EventNews.markRequests(requests);
    final news = {
      if (_section != _Section.mine && EventNews.hasDecision(mine))
        _Section.mine,
      if (_section != _Section.requests &&
          AuthStore.isAdmin &&
          EventNews.hasRequest(requests))
        _Section.requests,
    };
    if (!setEquals(news, _news)) setState(() => _news = news);
  }

  Future<void> _start() async {
    unawaited(_askForNews());
    _openInitialEvent();
    final hasAnswer = await _approved.refresh(
      force: widget.initialEventToken != null,
    );
    // the server does not list it any more
    if (mounted && hasAnswer && widget.initialEventToken != null) {
      widget.onInitialEventHandled?.call();
    }
  }

  void _openInitialEvent() {
    final token = widget.initialEventToken;
    if (token == null || _isOpening) return;
    final event = _approved.items
        ?.where((event) => event.publicToken == token)
        .firstOrNull;
    if (event == null) return;
    _isOpening = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _isOpening = false;
      if (!mounted) return;
      widget.onInitialEventHandled?.call();
      _open(event);
    });
  }

  EventFeed get _feed => switch (_section) {
    _Section.mine => _mine,
    _Section.past => _pastFeed,
    _ => _approved,
  };

  EventFeed get _pastFeed =>
      _past ??= _isSample ? EventFeed.memory(() => const []) : EventFeed.past();

  Future<void> _refresh({bool force = false}) => Future.wait([
    _feed.refresh(force: force),
    if (_onlyGoing) _pastFeed.refresh(force: force),
  ]);

  void _open(EventModel event) => unawaited(
    showEventSheet(
      context,
      event,
      openLink: widget.openLink,
      sampleGoing: _isSample ? () => _sampleAttendance(event.id) : null,
    ),
  );

  Future<void> _openMine(EventModel event) async {
    await showMyEventSheet(context, event);
    if (mounted) unawaited(_mine.refresh(force: true));
  }

  Future<void> _create() async {
    final isSent = await showEventFormSheet(context, day: _day);
    if (isSent && mounted) _show(_Section.mine);
  }

  void _show(_Section section) {
    if (_isSearching) _closeSearch();
    setState(() {
      _section = section;
      _day = null;
      _onlyGoing = false;
    });
    unawaited(_refresh());
    _lookForNews();
  }

  Future<void> _choose() async {
    final title = _title.currentContext?.findRenderObject();
    if (title is! RenderBox || _isMenuOpen) return;
    final sections = _sections;
    setState(() => _isMenuOpen = true);
    final picked = await showTitleMenu(
      context,
      top:
          title.localToGlobal(Offset(0, title.size.height / 2)).dy +
          kToolbarHeight / 2,
      labels: [for (final section in sections) _label(section)],
      marked: {for (final section in _news) sections.indexOf(section)},
      selected: sections.indexOf(_section),
    );
    if (!mounted) return;
    setState(() => _isMenuOpen = false);
    if (picked == null) return;
    _show(sections[picked]);
    unawaited(_countRoleTap(sections[picked]));
  }

  Future<void> _countRoleTap(_Section section) async {
    final switchRole = widget.onDevelopmentRoleSwitch;
    if (switchRole == null) return;
    _roleTapCount = section == _Section.upcoming ? _roleTapCount + 1 : 0;
    if (_roleTapCount < _roleTaps) return;
    _roleTapCount = 0;
    await switchRole();
  }

  void _openSearch() {
    setState(() {
      _section = _Section.upcoming;
      _isSearching = true;
      _day = null;
      _onlyGoing = false;
    });
    unawaited(_loadCategories());
  }

  // without them the search still works
  Future<void> _loadCategories() async {
    try {
      final categories = _isSample
          ? {for (final event in widget.sampleEvents!) event.category}.toList()
          : (await EventCache.instance.categories())
                .map((item) => item.name)
                .toList();
      if (!mounted) return;
      setState(() => _categories = categories);
    } on ApiException {
      return;
    }
  }

  void _closeSearch() {
    _searchText.clear();
    setState(() {
      _isSearching = false;
      _category = null;
    });
  }

  List<_Section> get _sections => [
    _Section.upcoming,
    _Section.past,
    _Section.mine,
    if (!_isSample && AuthStore.isAdmin) ...[
      _Section.requests,
      _Section.analytics,
    ],
  ];

  String _label(_Section section) {
    final strings = EventsL10n.current;
    return switch (section) {
      _Section.upcoming => strings.upcomingEvents,
      _Section.past => strings.past,
      _Section.mine => strings.myEvents,
      _Section.requests => strings.requests,
      _Section.analytics => strings.analytics,
    };
  }

  @override
  Widget build(BuildContext context) => PopScope(
    // the way back leaves the search first
    canPop: !_isSearching,
    onPopInvokedWithResult: (didPop, _) {
      if (!didPop && _isSearching) _closeSearch();
    },
    child: switch (_section) {
      _Section.requests => CoordinatorDashboardScreen(header: _bar()),
      _Section.analytics => EventManagerScreen(header: _bar()),
      _ => ListenableBuilder(
        listenable: Listenable.merge([
          _feed,
          if (_onlyGoing) _pastFeed,
          _searchText,
          if (!_isSample) ...[
            HostReminders.changes,
            if (HostReminders.current case final Listenable kept) kept,
          ],
        ]),
        builder: (context, _) => NumerScrollPage(
          title: _titleButton(),
          actions: _actions(),
          search: _section == _Section.upcoming ? _search() : null,
          onRefresh: () => _refresh(force: true),
          slivers: _slivers(context),
        ),
      ),
    },
  );

  void _setOnlyGoing(bool isOn) => setState(() {
    _onlyGoing = isOn;
    _day = null;
    if (isOn) unawaited(_pastFeed.refresh());
  });

  void _chooseCategory(String? category) =>
      setState(() => _category = category);

  void _chooseDay(DateTime? day) => setState(() => _day = day);

  EventGoing _sampleAttendance(int id) => EventGoing(
    isGoing: _sampleGoing.contains(id),
    toggle: () async {
      if (!mounted) return;
      setState(() {
        if (!_sampleGoing.remove(id)) _sampleGoing.add(id);
      });
    },
  );
}
