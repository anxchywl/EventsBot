import 'package:numer_ui/compat.dart';
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';

// a wide picture stays sharp after its sides are cut off
const double _spare = 2;

class EventCoverImage extends StatelessWidget {
  const EventCoverImage({
    super.key,
    required this.url,
    this.fit = BoxFit.cover,
    this.side,
  });

  final String? url;
  final BoxFit fit;

  // of a small square, which needs no full size picture in memory
  final double? side;

  @override
  Widget build(BuildContext context) {
    final coverUrl = url;
    if (coverUrl == null) return const _NoCover();
    final small = side;
    final cacheWidth = small == null
        ? null
        : (small * _spare * MediaQuery.devicePixelRatioOf(context)).round();
    final fallback = small == null ? const _NoCover() : const _MutedCover();
    if (coverUrl.startsWith('asset:')) {
      return Image.asset(
        coverUrl.substring('asset:'.length),
        fit: fit,
        cacheWidth: cacheWidth,
        errorBuilder: (_, _, _) => fallback,
      );
    }
    return CachedNetworkImage(
      imageUrl: coverUrl,
      fit: fit,
      memCacheWidth: cacheWidth,
      fadeInDuration: const Duration(milliseconds: 120),
      placeholder: (_, _) => const _MutedCover(),
      errorWidget: (_, _, _) => fallback,
    );
  }
}

class _MutedCover extends StatelessWidget {
  const _MutedCover();

  @override
  Widget build(BuildContext context) =>
      ColoredBox(color: AppColors.of(context).fieldBackground);
}

class _NoCover extends StatelessWidget {
  const _NoCover();

  @override
  Widget build(BuildContext context) => ColoredBox(
    color: AppColors.of(context).primaryLight,
    child: Center(
      child: AppIcon(
        AppIcons.calendar,
        size: 24,
        color: AppColors.of(context).primary,
      ),
    ),
  );
}
