import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:numer_ui/numer_ui.dart';

import '../../core/api_client.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';

typedef OpenExternal = Future<bool> Function(Uri url);

// the host owns url launching, this package keeps no launcher dependency
class EventsAddToGroupScreen extends StatelessWidget {
  const EventsAddToGroupScreen({
    super.key,
    required this.open,
    this.loadLink = requestAddToGroupLink,
  });

  final OpenExternal open;
  final Future<Uri> Function() loadLink;

  @override
  Widget build(BuildContext context) {
    return EventsStringsScope(
      child: _AddToGroupView(open: open, loadLink: loadLink),
    );
  }
}

class _AddToGroupView extends StatefulWidget {
  const _AddToGroupView({required this.open, required this.loadLink});

  final OpenExternal open;
  final Future<Uri> Function() loadLink;

  @override
  State<_AddToGroupView> createState() => _AddToGroupViewState();
}

class _AddToGroupViewState extends State<_AddToGroupView> {
  bool _opening = false;

  Future<void> _addToGroup() async {
    if (_opening) return;
    setState(() => _opening = true);
    var opened = false;
    try {
      opened = await widget.open(await widget.loadLink());
    } on ApiException {
      opened = false;
    } on PlatformException {
      opened = false;
    } on FormatException {
      opened = false;
    } on StateError {
      opened = false;
    } finally {
      if (mounted) setState(() => _opening = false);
    }
    if (!mounted || opened) return;
    showNumerMessage(
      context,
      EventsStrings.of(context).addToGroupFailed,
      isError: true,
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = EventsStrings.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(s.addToGroupTitle)),
      body: ListView(
        padding: const EdgeInsets.only(top: NumerSpace.lg),
        children: [
          _Note(s.addToGroupIntro, bottom: NumerSpace.xl),
          NumerSection(
            title: s.addToGroupDoesTitle,
            child: NumerBlock(
              children: [
                NumerRow(
                  leading: const Icon(Icons.campaign_outlined),
                  title: s.addToGroupPosts,
                  subtitle: s.addToGroupPostsDetail,
                ),
                NumerRow(
                  leading: const Icon(Icons.push_pin_outlined),
                  title: s.addToGroupDashboard,
                  subtitle: s.addToGroupDashboardDetail,
                ),
                NumerRow(
                  leading: const Icon(Icons.tune),
                  title: s.addToGroupSettings,
                  subtitle: s.addToGroupSettingsDetail,
                ),
              ],
            ),
          ),
          NumerSection(
            title: s.addToGroupSeesTitle,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                NumerBlock(
                  children: [
                    NumerRow(
                      leading: const Icon(Icons.smart_button_outlined),
                      title: s.addToGroupCommands,
                    ),
                    NumerRow(
                      leading: const Icon(Icons.visibility_off_outlined),
                      title: s.addToGroupMessages,
                    ),
                  ],
                ),
                _Note(s.addToGroupSeesNote, top: NumerSpace.sm),
              ],
            ),
          ),
          NumerSection(
            title: s.addToGroupRightsTitle,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                NumerBlock(
                  children: [
                    NumerRow(
                      leading: const Icon(Icons.delete_outline),
                      title: s.addToGroupDelete,
                      subtitle: s.addToGroupDeleteDetail,
                    ),
                    NumerRow(
                      leading: const Icon(Icons.push_pin_outlined),
                      title: s.addToGroupPin,
                      subtitle: s.addToGroupPinDetail,
                    ),
                  ],
                ),
                _Note(s.addToGroupRightsNote, top: NumerSpace.sm),
              ],
            ),
          ),
          NumerSection(
            title: s.addToGroupRemoveTitle,
            child: _Note(s.addToGroupRemoveNote),
          ),
        ],
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(NumerSpace.lg),
          child: FilledButton(
            onPressed: _opening ? null : _addToGroup,
            child: NumerButtonChild(
              label: s.addToGroupAction,
              loading: _opening,
              loadingHint: s.loading,
            ),
          ),
        ),
      ),
    );
  }
}

class _Note extends StatelessWidget {
  const _Note(this.text, {this.top = 0, this.bottom = 0});

  final String text;
  final double top;
  final double bottom;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(NumerSpace.lg, top, NumerSpace.lg, bottom),
      child: Text(
        text,
        style: context.text.body.copyWith(
          color: Theme.of(context).colorScheme.onSurfaceVariant,
        ),
      ),
    );
  }
}
