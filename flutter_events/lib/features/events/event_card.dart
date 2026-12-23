import 'package:numer_ui/compat.dart';
import 'package:flutter/material.dart';

import '../../core/campus_time.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';
import '../shared/event_cover_image.dart';

const double _side = 76;

// a request in the queue of a coordinator
class EventCard extends StatelessWidget {
  const EventCard({super.key, required this.event, this.onTap});

  final EventModel event;
  final VoidCallback? onTap;

  String? _timeUntil() {
    final left = eventStartsAt(event)?.difference(DateTime.now());
    if (left == null || left.isNegative) return null;
    final strings = EventsL10n.current;
    if (left.inMinutes < 60) {
      return strings.durationMinutes('${left.inMinutes.clamp(1, 60)}');
    }
    return left.inHours < 24
        ? strings.durationHours('${left.inHours}')
        : strings.durationDays('${left.inDays}');
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final timeUntil = _timeUntil();
    return MergeSemantics(
      child: Semantics(
        button: onTap != null,
        child: AppCard(
          onTap: onTap,
          padding: const EdgeInsets.all(AppSpacing.md),
          clipBehavior: Clip.antiAlias,
          child: Row(
            spacing: AppSpacing.md,
            children: [
              ClipRRect(
                borderRadius: AppSpacing.borderRadiusSm,
                child: SizedBox.square(
                  dimension: _side,
                  child: EventCoverImage(url: event.coverUrl),
                ),
              ),
              Expanded(
                child: _EventCardText(event: event, theme: theme),
              ),
              if (timeUntil != null)
                Text(
                  timeUntil,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.of(context).textSecondary,
                    fontWeight: FontWeight.w500,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _EventCardText extends StatelessWidget {
  const _EventCardText({required this.event, required this.theme});

  final EventModel event;
  final ThemeData theme;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: _side),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.center,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            event.title,
            style: theme.textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
          ),
          const SizedBox(height: 3),
          Text(
            event.organizerName,
            style: theme.textTheme.bodySmall?.copyWith(
              color: AppColors.of(context).textSecondary,
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          Text(
            event.location,
            style: theme.textTheme.bodySmall?.copyWith(
              color: AppColors.of(context).textSecondary,
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ],
      ),
    );
  }
}
