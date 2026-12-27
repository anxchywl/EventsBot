part of '../event_manager_screen.dart';

class _AnalyticsPanel<T> extends StatefulWidget {
  const _AnalyticsPanel({
    required this.title,
    required this.tag,
    required this.cacheKey,
    required this.fetch,
    required this.builder,
    required this.encode,
    required this.scrollingListenable,
    this.decode,
    this.persistKey,
    this.onResult,
    this.centerTitle = false,
    required this.skeleton,
    super.key,
  });

  final String title;

  /// Invalidation tag: the panel wakes only when this tag is bumped.
  final String tag;

  /// Filter-specific cache key (changes when the active filters change).
  final String cacheKey;

  /// The authoritative network read.
  final Future<T> Function() fetch;

  final Widget Function(T data) builder;

  /// Canonical JSON encoding, used both as the change signature (equality guard
  /// + cross-fade key) and, for a default view, the offline snapshot payload.
  final Object Function(T value) encode;

  /// Decodes an offline snapshot back to [T]; null for panels that never persist.
  final T Function(Object json)? decode;

  /// Non-null only for the default view — enables bounded offline persistence.
  final String? persistKey;

  /// Reports whether this revalidation fell back to cached data while offline.
  final void Function(bool offline)? onResult;

  final ValueListenable<bool> scrollingListenable;
  final bool centerTitle;
  final Widget skeleton;

  @override
  State<_AnalyticsPanel<T>> createState() => _AnalyticsPanelState<T>();
}

class _AnalyticsPanelState<T> extends State<_AnalyticsPanel<T>>
    with AutomaticKeepAliveClientMixin {
  T? _data;
  Object? _error;
  bool _loading = false;
  int _requestId = 0;
  String? _signature;
  Timer? _applyResultTimer;
  Listenable? _tagListenable;

  @override
  void initState() {
    super.initState();
    _tagListenable = AnalyticsCache.instance.tagListenable(widget.tag);
    _tagListenable!.addListener(_onTagBump);
    _bootstrap();
  }

  @override
  void dispose() {
    _applyResultTimer?.cancel();
    _tagListenable?.removeListener(_onTagBump);
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant _AnalyticsPanel<T> oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.tag != widget.tag) {
      _tagListenable?.removeListener(_onTagBump);
      _tagListenable = AnalyticsCache.instance.tagListenable(widget.tag);
      _tagListenable!.addListener(_onTagBump);
    }
    if (oldWidget.cacheKey != widget.cacheKey) {
      // Filters changed: adopt the new key's cached value instantly if we have
      // it (no skeleton flash), otherwise show the skeleton while it loads.
      final cached = AnalyticsCache.instance.peek<T>(widget.cacheKey);
      if (cached != null) {
        _data = cached;
        _signature = _sig(cached);
        _load(showLoading: false);
      } else {
        _load(showLoading: true, clearData: true);
      }
    }
  }

  // Instant paint from memory or the offline snapshot, then revalidate.
  void _bootstrap() {
    final cached = AnalyticsCache.instance.peek<T>(widget.cacheKey);
    if (cached != null) {
      _data = cached;
      _signature = _sig(cached);
    } else if (widget.decode != null && widget.persistKey != null) {
      final raw = AnalyticsCache.instance.readSnapshot(widget.persistKey!);
      if (raw != null) {
        try {
          _data = widget.decode!(raw);
          _signature = _sig(_data as T);
        } catch (_) {
          // incompatible/corrupt snapshot: discard and fall back to a skeleton
          _data = null;
        }
      }
    }
    _load(showLoading: _data == null);
  }

  // A tag bump (poll / realtime signal / local mutation) always revalidates
  // through the network, keeping the current value visible meanwhile.
  void _onTagBump() => _load(showLoading: false, revalidate: true);

  String? _sig(T value) {
    try {
      return jsonEncode(widget.encode(value));
    } catch (_) {
      return null;
    }
  }

  Future<void> _load({
    bool showLoading = false,
    bool revalidate = false,
    bool clearData = false,
  }) async {
    final requestId = ++_requestId;
    if (clearData) {
      _applyResultTimer?.cancel();
      setState(() {
        _data = null;
        _signature = null;
        _loading = true;
        _error = null;
      });
    } else if (showLoading && _data == null) {
      setState(() {
        _loading = true;
        _error = null;
      });
    } else if (_error != null) {
      setState(() => _error = null);
    }
    try {
      final result = revalidate
          ? await AnalyticsCache.instance.revalidate<T>(
              widget.cacheKey,
              widget.fetch,
              tag: widget.tag,
            )
          : await AnalyticsCache.instance.get<T>(
              widget.cacheKey,
              widget.fetch,
              tag: widget.tag,
            );
      if (!mounted || requestId != _requestId) return;
      _applyResult(result, requestId);
      widget.onResult?.call(false);
    } catch (e) {
      if (!mounted || requestId != _requestId) return;
      if (_data != null) {
        // Keep the last value visible; only a network gap is treated as offline.
        widget.onResult?.call(e is NetworkException);
        if (_loading) setState(() => _loading = false);
      } else {
        setState(() {
          _error = e;
          _loading = false;
        });
      }
    }
  }

  void _applyResult(T result, int requestId) {
    _applyResultTimer?.cancel();
    // Defer only the *visual* apply while the user is actively scrolling; the
    // cache is already updated and a newer request supersedes this one.
    if (widget.scrollingListenable.value) {
      _applyResultTimer = Timer(const Duration(milliseconds: 250), () {
        if (!mounted || requestId != _requestId) return;
        _applyResult(result, requestId);
      });
      return;
    }
    _persist(result);
    final newSignature = _sig(result);
    // Equality guard: identical data must not rebuild or animate.
    if (_data != null && newSignature != null && newSignature == _signature) {
      if (_loading) setState(() => _loading = false);
      return;
    }
    setState(() {
      _data = result;
      _signature = newSignature;
      _loading = false;
    });
  }

  void _persist(T value) {
    final key = widget.persistKey;
    if (key == null) return;
    try {
      AnalyticsCache.instance.writeSnapshot(key, widget.encode(value));
    } catch (_) {
      // persistence is best-effort; never let it break rendering
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return _PanelCard(
      title: widget.title,
      centerTitle: widget.centerTitle,
      child: NumerStepMorph(child: _buildBody()),
    );
  }

  Widget _buildBody() {
    if (_data != null) {
      // Keyed by the value signature so a genuine change cross-fades while an
      // identical value (same key) never triggers a transition.
      return KeyedSubtree(
        key: ValueKey('data:${_signature ?? _requestId}'),
        child: widget.builder(_data as T),
      );
    }
    if (_loading) {
      return KeyedSubtree(
        key: const ValueKey('skeleton'),
        child: widget.skeleton,
      );
    }
    if (_error != null) {
      return KeyedSubtree(
        key: const ValueKey('error'),
        child: _PanelError(onRetry: () => _load(showLoading: true)),
      );
    }
    return KeyedSubtree(
      key: const ValueKey('empty'),
      child: _EmptyInsight(
        icon: Icons.insights_outlined,
        text: EventsL10n.current.nothingYet,
      ),
    );
  }

  @override
  bool get wantKeepAlive => true;
}

// ── Shared chrome: card, error, empty ──────────────────────────────

class _PanelCard extends StatelessWidget {
  const _PanelCard({
    required this.title,
    required this.child,
    this.centerTitle = false,
  });

  final String title;
  final Widget child;
  final bool centerTitle;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppColors.of(context).surface,
        borderRadius: AppSpacing.borderRadiusMd,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  title,
                  textAlign: centerTitle ? TextAlign.center : TextAlign.start,
                  style: AppTextStyles.of(context).sectionHeader,
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          child,
        ],
      ),
    );
  }
}

class _PanelError extends StatelessWidget {
  const _PanelError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: AppColors.of(context).errorLight,
        borderRadius: AppSpacing.borderRadiusMd,
      ),
      child: Row(
        children: [
          Icon(
            Icons.error_outline,
            color: AppColors.of(context).error,
            size: AppSpacing.iconSm,
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              EventsL10n.current.failedToLoad,
              style: AppTextStyles.of(
                context,
              ).bodyMedium.copyWith(color: AppColors.of(context).error),
            ),
          ),
          AppTextButton(text: EventsL10n.current.retry, onPressed: onRetry),
        ],
      ),
    );
  }
}

// ── Panel bodies ─────────────────────────────────────────────────────────────
