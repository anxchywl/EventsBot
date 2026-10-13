import 'package:flutter/material.dart';

import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../l10n/events_strings.dart';
import '../coordinator/coordinator_dashboard_screen.dart';
import '../event_manager/event_manager_screen.dart';
import '../events/events_screen.dart';
import '../my_events/my_events_screen.dart';

class HostTabs extends StatefulWidget {
  const HostTabs({
    super.key,
    this.initialEventToken,
    this.onInitialEventHandled,
  });

  final String? initialEventToken;
  final VoidCallback? onInitialEventHandled;

  @override
  State<HostTabs> createState() => _HostTabsState();
}

class _HostTabsState extends State<HostTabs> {
  @override
  void initState() {
    super.initState();
    EventCache.instance.attachRealtime();
  }

  List<({String label, Widget body})> get _tabs => [
    (
      label: EventsL10n.current.events,
      body: EventsScreen(
        hostChrome: true,
        initialEventToken: widget.initialEventToken,
        onInitialEventHandled: widget.onInitialEventHandled,
      ),
    ),
    (
      label: EventsL10n.current.myRequests,
      body: const MyEventsScreen(hostChrome: true),
    ),
    if (AuthStore.isAdmin) ...[
      (
        label: EventsL10n.current.requests,
        body: const CoordinatorDashboardScreen(hostChrome: true),
      ),
      (
        label: EventsL10n.current.analytics,
        body: const EventManagerScreen(hostChrome: true),
      ),
    ],
  ];

  @override
  Widget build(BuildContext context) {
    final tabs = _tabs;
    return DefaultTabController(
      // a role change alters the tab count, which the controller cannot follow
      key: ValueKey(tabs.length),
      length: tabs.length,
      child: Builder(
        builder: (context) {
          final controller = DefaultTabController.of(context);
          return Column(
            children: [
              TabBar(
                // four labels do not fit a phone width in russian or kazakh
                isScrollable: tabs.length > 2,
                tabAlignment: tabs.length > 2 ? TabAlignment.start : null,
                tabs: [for (final tab in tabs) Tab(text: tab.label)],
              ),
              Expanded(
                // an indexed stack keeps every tab's filters and scroll, a tab view drops the hidden ones
                child: ListenableBuilder(
                  listenable: controller,
                  builder: (context, _) => IndexedStack(
                    index: controller.index,
                    children: [for (final tab in tabs) tab.body],
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}
