import 'package:numer_ui/compat.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/api_client.dart';
import '../../core/auth_store.dart';
import '../../core/cache_store.dart';
import '../../l10n/events_formats.dart';
import '../../l10n/events_strings.dart';
import '../../models/event_model.dart';

part 'owner_analytics_parts.dart';

Future<void> openOwnerAnalytics(BuildContext context, EventModel event) =>
    Navigator.of(context, rootNavigator: true).push(
      MaterialPageRoute<void>(
        builder: (_) =>
            EventsStringsScope(child: OwnerAnalyticsScreen(event: event)),
      ),
    );

// how one published event of mine is doing
class OwnerAnalyticsScreen extends StatefulWidget {
  const OwnerAnalyticsScreen({super.key, required this.event});

  final EventModel event;

  @override
  State<OwnerAnalyticsScreen> createState() => _OwnerAnalyticsScreenState();
}

class _OwnerAnalyticsScreenState extends State<OwnerAnalyticsScreen> {
  late final String _key = 'owner-event|${AuthStore.userId}|${widget.event.id}';
  late final _saved = AnalyticsCache.instance.peekFresh<Map<String, dynamic>>(
    _key,
  );
  late Future<Map<String, dynamic>> _loading = _load();

  Future<Map<String, dynamic>> _load() => AnalyticsCache.instance.get(
    _key,
    () => fetchOwnerEventAnalytics(widget.event.id),
  );

  @override
  Widget build(BuildContext context) => NumerScrollPage(
    title: NumerFittedTitle(EventsL10n.current.analytics),
    slivers: [
      SliverPadding(
        padding: EdgeInsets.fromLTRB(
          NumerSpace.lg,
          NumerSpace.sm,
          NumerSpace.lg,
          NumerSpace.xxxl + MediaQuery.paddingOf(context).bottom,
        ),
        sliver: SliverToBoxAdapter(child: _ownerAnalyticsSection()),
      ),
    ],
  );

  Widget _ownerAnalyticsSection() {
    return FutureBuilder<Map<String, dynamic>>(
      future: _loading,
      initialData: _saved,
      builder: (context, snapshot) {
        if (!snapshot.hasData &&
            snapshot.connectionState != ConnectionState.done) {
          return const _OwnerAnalyticsSkeleton();
        }
        if (snapshot.hasError || snapshot.data == null) {
          return NumerErrorState(
            message: EventsL10n.current.failedToLoad,
            retryLabel: EventsL10n.current.retry,
            onRetry: () => setState(() => _loading = _load()),
          );
        }
        final data = snapshot.data!;
        final engagement = data['engagement'] as Map<String, dynamic>;
        final moderation = data['moderation'] as Map<String, dynamic>? ?? {};
        final ratings =
            data['rating_distribution'] as Map<String, dynamic>? ?? {};
        final history =
            (moderation['history'] as List<dynamic>?) ?? const <dynamic>[];
        final viewsOverTime =
            (data['views_over_time'] as List<dynamic>?) ?? const <dynamic>[];
        final content = Column(
          children: [
            _analyticsCard(EventsL10n.current.moderationHealth, [
              _OwnerStat(
                EventsL10n.current.totalReviewTime,
                _duration(moderation['total_review_seconds']),
              ),
              _OwnerStat(
                EventsL10n.current.reviewIterations,
                moderation['review_iterations'] ?? 0,
              ),
              _OwnerStat(
                EventsL10n.current.needsChangesCount,
                moderation['needs_changes_count'] ?? 0,
              ),
              _OwnerStat(
                EventsL10n.current.resubmissionCount,
                moderation['resubmission_count'] ?? 0,
              ),
            ], timelineEntries: history),
            const SizedBox(height: AppSpacing.lg),
            _analyticsCard(EventsL10n.current.engagement, [
              _OwnerStat(
                EventsL10n.current.eventViews,
                engagement['views'],
                span: 2,
              ),
              _OwnerStat(
                EventsL10n.current.registrationClicks,
                engagement['register_clicks'],
              ),
              _OwnerStat(EventsL10n.current.shares, engagement['share_clicks']),
              _OwnerStat(
                EventsL10n.current.reminders,
                engagement['reminder_creates'],
              ),
              _OwnerStat(
                EventsL10n.current.totalFavorites,
                engagement['favorites_added'] ?? 0,
              ),
            ], viewTrend: viewsOverTime),
            const SizedBox(height: AppSpacing.lg),
            _ratingsCard(
              data['average_rating'],
              data['total_reviews'],
              ratings,
            ),
          ],
        );
        if (_saved != null) return content;
        return TweenAnimationBuilder<double>(
          tween: Tween(begin: 0, end: 1),
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOut,
          builder: (context, opacity, child) =>
              Opacity(opacity: opacity, child: child),
          child: content,
        );
      },
    );
  }

  Widget _analyticsCard(
    String title,
    List<_OwnerStat> metrics, {
    List<dynamic> timelineEntries = const [],
    List<dynamic> viewTrend = const [],
    Object? averageRating,
    Object? totalReviews,
    Map<String, dynamic> ratingDistribution = const {},
    bool emptyRatings = false,
  }) {
    return AppCard(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: double.infinity,
            child: Text(
              title,
              textAlign: TextAlign.center,
              style: AppTextStyles.of(context).titleMedium,
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          _OwnerStatGrid(stats: metrics),
          if (timelineEntries.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.lg),
            Text(
              EventsL10n.current.moderationTimeline,
              style: AppTextStyles.of(context).titleMedium,
            ),
            const SizedBox(height: AppSpacing.md),
            for (var index = 0; index < timelineEntries.length; index++)
              _OwnerTimelineEntry(
                entry: timelineEntries[index] as Map<String, dynamic>,
                isLast: index == timelineEntries.length - 1,
              ),
          ],
          if (viewTrend.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.lg),
            _OwnerViewsOverTime(points: viewTrend),
          ],
          if (!emptyRatings && totalReviews != null) ...[
            _OwnerRatingsSummary(
              average: averageRating,
              total: totalReviews,
              distribution: ratingDistribution,
            ),
          ],
          if (emptyRatings)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: AppSpacing.md),
              child: Center(
                child: Text(
                  EventsL10n.current.nothingYet,
                  style: AppTextStyles.of(
                    context,
                  ).bodyMedium.copyWith(color: AppColors.of(context).grey),
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _ratingsCard(
    Object? average,
    Object? total,
    Map<String, dynamic> distribution,
  ) {
    if (total == 0) {
      return _analyticsCard(
        EventsL10n.current.ratings,
        const [],
        emptyRatings: true,
      );
    }
    return _analyticsCard(
      EventsL10n.current.ratings,
      const [],
      averageRating: average,
      totalReviews: total,
      ratingDistribution: distribution,
    );
  }

  String _duration(Object? value) {
    if (value == null) return '—';
    final seconds = (value as num).toDouble();
    if (seconds < 60) {
      return EventsL10n.current.durationSeconds('${seconds.round()}');
    }
    final minutes = seconds / 60;
    if (minutes < 60) {
      return EventsL10n.current.durationMinutes('${minutes.round()}');
    }
    final hours = minutes / 60;
    if (hours < 24) {
      return EventsL10n.current.durationHours(
        formatDecimal(hours, digits: hours < 10 ? 1 : 0),
      );
    }
    final days = hours / 24;
    return EventsL10n.current.durationDays(
      formatDecimal(days, digits: days < 10 ? 1 : 0),
    );
  }
}
