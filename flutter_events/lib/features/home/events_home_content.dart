part of 'events_home_screen.dart';

extension _EventsHomeContent on _EventsHomeScreenState {
  String get _heading => switch (_section) {
    _Section.upcoming => EventsL10n.current.events,
    _Section.past => EventsL10n.current.pastEvents,
    final section => _label(section),
  };

  Widget _bar() => NumerPageBar(title: _titleButton(), actions: _actions());

  Widget _titleButton() => Row(
    mainAxisSize: MainAxisSize.min,
    spacing: NumerSpace.xs,
    children: [
      Flexible(
        child: NumerTitleButton(
          key: _title,
          label: _heading,
          isOpen: _isMenuOpen,
          semanticLabel: _news.isEmpty
              ? null
              : EventsL10n.current.hasNews(_heading),
          onTap: () => unawaited(_choose()),
        ),
      ),
      NewsDot(isShown: _news.isNotEmpty),
    ],
  );

  NumerSearch _search() => NumerSearch(
    isOpen: _isSearching,
    controller: _searchText,
    focus: _searchFocus,
    tooltip: EventsL10n.current.search,
    hint: EventsL10n.current.searchHint,
    maxLength: eventSearchMaxLength,
    onOpen: _openSearch,
  );

  Widget? _telegramLink() {
    final open = widget.openLink;
    if (open == null || AuthStore.host == null) return null;
    return NumerIconAction(
      icon: const Icon(Icons.telegram),
      tooltip: EventsL10n.current.linkTelegram,
      onPressed: () => unawaited(
        showTelegramLinkSheet(
          context,
          open: open,
          onChanged: () {
            if (mounted) unawaited(_mine.refresh(force: true));
          },
        ),
      ),
    );
  }

  List<Widget> _actions() {
    final strings = EventsL10n.current;
    return [
      if (!_isSample && _section == _Section.mine)
        ?widget.accountAction ?? _telegramLink(),
      if (_section == _Section.upcoming &&
          (_isSample || HostReminders.current != null))
        GoingAction(isOn: _onlyGoing, onChanged: _setOnlyGoing),
      if (!_isSample)
        NumerIconAction(
          icon: const Icon(Icons.add_rounded, size: 28),
          tooltip: strings.newEvent,
          onPressed: () => unawaited(_create()),
        ),
    ];
  }

  bool _isListed(EventModel event) =>
      (_isSample || !isEventOver(event)) && (!_onlyGoing || _isGoing(event));

  bool _isGoing(EventModel event) => _isSample
      ? _sampleGoing.contains(event.id)
      : HostReminders.current?.isSet(event.id) ?? false;

  List<Widget> _slivers(BuildContext context) {
    final events = _feed.items ?? const <EventModel>[];
    final today = campusToday();
    final strings = EventsL10n.current;
    return switch (_section) {
      _Section.mine => [
        _swap(
          _list(strings.nothing, const EventListSkeleton.mine(), [
            for (final event in events) _mineLine(event, today),
          ]),
        ),
      ],
      _Section.past => [
        _swap(
          _list(
            strings.nothing,
            const EventListSkeleton.past(),
            pastLines(events, today: today, onOpen: _open),
          ),
        ),
      ],
      _ => _upcoming(context, eventsByStart(events.where(_isListed)), today),
    };
  }

  List<Widget> _upcoming(
    BuildContext context,
    List<EventModel> events,
    DateTime today,
  ) {
    final day = _day;
    final shown = _isSearching
        ? findEvents(events, text: _searchText.text, category: _category)
        : day == null
        ? events
        : [
            for (final event in events)
              if (eventDay(event) == day) event,
          ];
    final busy = {for (final event in events) ?eventDay(event)};
    return [
      SliverToBoxAdapter(
        child: NumerStepMorph(
          child: _isSearching
              ? CategoryChooser(
                  key: const ValueKey('categories'),
                  categories: _categories,
                  selected: _category,
                  onSelect: _chooseCategory,
                )
              : DayStrip(
                  key: const ValueKey('days'),
                  today: today,
                  chosen: day,
                  busy: busy,
                  onChoose: _chooseDay,
                ),
        ),
      ),
      _swap(
        part: (_onlyGoing, day),
        _list(
          _isSearching
              ? EventsL10n.current.nothingFound
              : EventsL10n.current.nothing,
          const EventListSkeleton.upcoming(),
          [
            ...dayGroups(context, events: shown, today: today, onOpen: _open),
            if (_onlyGoing && day == null)
              ...pastGroup(
                (_pastFeed.items ?? const []).where(_isGoing),
                today: today,
                onOpen: _open,
              ),
          ],
        ),
      ),
    ];
  }

  // the first answer fades in over the shape of its rows
  Widget _swap(Widget list, {Object? part}) => NumerSliverSwap(
    key: ValueKey(_section),
    shown: (part, _feed.items == null, _feed.error == null),
    sliver: list,
  );

  Widget _list(String emptyText, Widget skeleton, List<Widget> children) =>
      FeedSliver(
        feed: _feed,
        emptyText: emptyText,
        skeleton: skeleton,
        children: children,
      );

  Widget _mineLine(EventModel event, DateTime today) => EventLine(
    key: ValueKey(event.id),
    title: event.title,
    detail: eventDate(event, today),
    trailing: NumerStatusLabel(event.statusLabel, tone: event.statusTone),
    onTap: () => unawaited(_openMine(event)),
  );
}
