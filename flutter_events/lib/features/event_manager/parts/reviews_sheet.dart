part of '../event_manager_screen.dart';

class _ReviewsSheet extends StatefulWidget {
  const _ReviewsSheet({required this.eventId});

  final int eventId;

  @override
  State<_ReviewsSheet> createState() => _ReviewsSheetState();
}

class _ReviewsSheetState extends State<_ReviewsSheet> {
  static const _pageSize = 20;

  final List<EventReview> _items = [];
  // Starts false so the initial [_loadMore] in initState actually runs — the
  // method short-circuits while a load is already in flight.
  bool _loading = false;
  bool _hasMore = true;
  Object? _error;
  int _offset = 0;

  @override
  void initState() {
    super.initState();
    _loadMore();
  }

  Future<void> _loadMore() async {
    if (!_hasMore || _loading) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final page = await fetchEventReviews(
        widget.eventId,
        limit: _pageSize,
        offset: _offset,
      );
      if (!mounted) return;
      setState(() {
        _items.addAll(page);
        _offset += page.length;
        _hasMore = page.length == _pageSize;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return DraggableScrollableSheet(
      initialChildSize: 0.4,
      minChildSize: 0.3,
      maxChildSize: 0.8,
      expand: false,
      builder: (context, scrollController) {
        return Container(
          decoration: BoxDecoration(
            color: AppColors.of(context).background,
            borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
          ),
          child: Column(
            children: [
              // ── Handle + title ────────────────────────────────────────
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: AppSpacing.md,
                ),
                child: Text(
                  EventsL10n.current.allReviews,
                  textAlign: TextAlign.center,
                  style: AppTextStyles.of(context).sectionHeader,
                ),
              ),
              const Divider(height: 1),
              // ── Body ──────────────────────────────────────────────────
              Expanded(child: _buildBody(scrollController)),
            ],
          ),
        );
      },
    );
  }

  Widget _buildBody(ScrollController scrollController) {
    if (_loading && _items.isEmpty) {
      return ListView(
        controller: scrollController,
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.lg,
          AppSpacing.sm,
          AppSpacing.lg,
          AppSpacing.lg,
        ),
        children: List.filled(_waitingReviews, const ReviewCardSkeleton()),
      );
    }
    if (_error != null && _items.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              EventsL10n.current.failedToLoad,
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(color: AppColors.of(context).error),
            ),
            const SizedBox(height: AppSpacing.sm),
            AppTextButton(
              text: EventsL10n.current.retry,
              onPressed: () {
                setState(() {
                  _loading = false;
                });
                _loadMore();
              },
            ),
          ],
        ),
      );
    }
    if (_items.isEmpty) {
      return Center(
        child: Text(
          EventsL10n.current.noReviewsYet,
          style: AppTextStyles.of(
            context,
          ).bodyMedium.copyWith(color: AppColors.of(context).grey),
        ),
      );
    }
    // Trigger the next page as the list approaches the bottom. The list is
    // driven by the DraggableScrollableSheet's controller, so pagination has to
    // hang off scroll notifications rather than a detached ScrollController.
    return NotificationListener<ScrollNotification>(
      onNotification: (notification) {
        final m = notification.metrics;
        if (m.axis == Axis.vertical &&
            m.pixels >= m.maxScrollExtent - 200 &&
            _hasMore &&
            !_loading) {
          _loadMore();
        }
        return false;
      },
      child: ListView.builder(
        controller: scrollController,
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.lg,
          AppSpacing.sm,
          AppSpacing.lg,
          AppSpacing.lg,
        ),
        itemCount: _items.length + (_hasMore ? 1 : 0),
        itemBuilder: (context, i) {
          if (i == _items.length) {
            if (_error != null) {
              return Center(
                child: Padding(
                  padding: const EdgeInsets.only(top: AppSpacing.md),
                  child: AppTextButton(
                    text: EventsL10n.current.retry,
                    onPressed: () {
                      setState(() => _loading = false);
                      _loadMore();
                    },
                  ),
                ),
              );
            }
            if (_loading) {
              return const ReviewCardSkeleton();
            }
            return const SizedBox.shrink();
          }
          return Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.sm),
            child: _ReviewCard(review: _items[i], index: i),
          );
        },
      ),
    );
  }
}

class _ReviewCard extends StatefulWidget {
  const _ReviewCard({required this.review, required this.index});

  final EventReview review;
  final int index;

  @override
  State<_ReviewCard> createState() => _ReviewCardState();
}

class _ReviewCardState extends State<_ReviewCard>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;
  late final Animation<double> _fade;
  late final Animation<Offset> _slide;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 350),
    );
    _fade = CurvedAnimation(parent: _ctrl, curve: Curves.easeOut);
    _slide = Tween<Offset>(
      begin: const Offset(0, 0.12),
      end: Offset.zero,
    ).animate(CurvedAnimation(parent: _ctrl, curve: Curves.easeOutCubic));

    // stagger each card by its index so they cascade in
    Future.delayed(Duration(milliseconds: widget.index * 60), () {
      if (mounted) _ctrl.forward();
    });
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final review = widget.review;
    final hasContent = review.content != null && review.content!.isNotEmpty;

    return FadeTransition(
      opacity: _fade,
      child: SlideTransition(
        position: _slide,
        child: Container(
          decoration: BoxDecoration(
            color: AppColors.of(context).fieldBackground,
            borderRadius: AppSpacing.borderRadiusMd,
          ),
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // ── Header: avatar + name + stars ─────────────────────────
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  _Avatar(photoUrl: review.photoUrl, name: review.displayName),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          review.displayName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.of(
                            context,
                          ).bodyMedium.copyWith(fontWeight: FontWeight.w700),
                        ),
                        if (review.username != null)
                          Text(
                            '@${review.username}',
                            style: AppTextStyles.of(context).bodySmall.copyWith(
                              color: AppColors.of(context).grey,
                            ),
                          ),
                      ],
                    ),
                  ),
                  _StarPills(score: review.score),
                ],
              ),
              // ── Review text ───────────────────────────────────────────
              if (hasContent) ...[
                const SizedBox(height: AppSpacing.sm),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                    vertical: AppSpacing.sm,
                  ),
                  decoration: BoxDecoration(
                    color: AppColors.of(context).surface,
                    borderRadius: BorderRadius.circular(AppSpacing.sm),
                  ),
                  child: Text(
                    review.content!,
                    style: AppTextStyles.of(context).bodyMedium,
                  ),
                ),
              ],
              // ── Date ──────────────────────────────────────────────────
              const SizedBox(height: AppSpacing.xs),
              Align(
                alignment: Alignment.centerRight,
                child: Text(
                  _fmtDate(review.createdAt),
                  style: AppTextStyles.of(
                    context,
                  ).bodySmall.copyWith(color: AppColors.of(context).grey),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  static String _fmtDate(String value) {
    final date = DateTime.tryParse(value)?.toLocal();
    return date == null ? value : formatDate(date);
  }
}

/// Five filled/empty star dots with the numeric score.
class _StarPills extends StatelessWidget {
  const _StarPills({required this.score});

  final int score;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (var i = 1; i <= 5; i++)
          Padding(
            padding: const EdgeInsets.only(left: 2),
            child: Icon(
              i <= score ? Icons.star_rounded : Icons.star_outline_rounded,
              size: 16,
              color: i <= score
                  ? AppColors.of(context).primary
                  : AppColors.of(context).lightGrey,
            ),
          ),
      ],
    );
  }
}

class _Avatar extends StatelessWidget {
  const _Avatar({this.photoUrl, required this.name});

  final String? photoUrl;
  final String name;

  @override
  Widget build(BuildContext context) {
    final initials = name.trim().isEmpty
        ? '?'
        : name
              .trim()
              .split(RegExp(r'\s+'))
              .where((w) => w.isNotEmpty)
              .take(2)
              .map((w) => w[0].toUpperCase())
              .join();
    final hasPhoto = photoUrl != null && photoUrl!.isNotEmpty;
    return CircleAvatar(
      radius: 22,
      backgroundColor: AppColors.of(context).primaryLight,
      // Foreground image sits over the initials; if it fails to load the
      // initials remain visible instead of a broken-image glyph.
      foregroundImage: hasPhoto ? NetworkImage(photoUrl!) : null,
      onForegroundImageError: hasPhoto ? (_, _) {} : null,
      child: Text(
        initials,
        style: AppTextStyles.of(context).bodySmall.copyWith(
          color: AppColors.of(context).primary,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}
