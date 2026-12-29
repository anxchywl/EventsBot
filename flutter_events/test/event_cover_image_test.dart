import 'dart:convert';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:events_feature/features/shared/event_cover_image.dart';
import 'package:events_feature/models/event_model.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:numer_ui/compat.dart';

import 'events_test_support.dart';

void main() {
  group('EventCoverImage', () {
    testWidgets('renders the calendar tile when there is no cover', (
      tester,
    ) async {
      await tester.pumpWidget(
        _themed(
          const Directionality(
            textDirection: TextDirection.ltr,
            child: EventCoverImage(url: null),
          ),
        ),
      );

      // no network image is built for a removed cover
      expect(find.byType(CachedNetworkImage), findsNothing);
      expect(find.byType(ColoredBox), findsOneWidget);
      expect(find.byType(AppIcon), findsOneWidget);
    });

    testWidgets('uses the disk-cached network image when a cover url exists', (
      tester,
    ) async {
      await tester.pumpWidget(
        _themed(
          const Directionality(
            textDirection: TextDirection.ltr,
            child: EventCoverImage(
              url: 'https://host/api/events/tok/cover?v=fid-1',
            ),
          ),
        ),
      );

      final widget = tester.widget<CachedNetworkImage>(
        find.byType(CachedNetworkImage),
      );
      // the versioned URL is what keys the on-disk cache: unchanged -> disk hit,
      // replaced -> new key -> one re-download
      expect(widget.imageUrl, 'https://host/api/events/tok/cover?v=fid-1');
    });

    testWidgets('loads a full host asset key with thumbnail sizing', (
      tester,
    ) async {
      const key = 'packages/host_app/assets/sample.png';
      final event = EventModel.fromJson({
        ...eventJson(),
        'cover_url': 'asset:$key',
      });
      final bundle = _CoverBundle(key);
      await tester.pumpWidget(
        eventsTestApp(
          DefaultAssetBundle(
            bundle: bundle,
            child: EventCoverImage(url: event.coverUrl, side: 72),
          ),
        ),
      );

      final image = tester.widget<Image>(find.byType(Image));
      final provider = image.image as ResizeImage;
      expect((provider.imageProvider as AssetImage).assetName, key);
      expect(provider.width, (144 * tester.view.devicePixelRatio).round());
      expect(image.fit, BoxFit.cover);
      expect(find.byType(CachedNetworkImage), findsNothing);
      await tester.runAsync(() async {
        await precacheImage(
          image.image,
          tester.element(find.byType(Image)),
          onError: (error, _) => fail('asset failed to load: $error'),
        );
      });
      expect(bundle.loaded, contains(key));
    });

    testWidgets('a missing asset uses the detail and thumbnail fallbacks', (
      tester,
    ) async {
      const url = 'asset:missing.png';
      await tester.pumpWidget(
        eventsTestApp(
          const Column(
            children: [
              EventCoverImage(url: url),
              EventCoverImage(url: url, side: 72),
            ],
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(CachedNetworkImage), findsNothing);
      expect(
        find.descendant(
          of: find.byType(EventCoverImage),
          matching: find.byType(ColoredBox),
        ),
        findsNWidgets(2),
      );
      expect(find.byType(AppIcon), findsOneWidget);
    });
  });
}

class _CoverBundle extends CachingAssetBundle {
  _CoverBundle(this.assetKey);

  final String assetKey;
  final loaded = <String>[];

  @override
  Future<ByteData> load(String key) async {
    loaded.add(key);
    if (key == 'AssetManifest.bin') {
      return const StandardMessageCodec().encodeMessage({assetKey: []})!;
    }
    expect(key, assetKey);
    return ByteData.sublistView(
      base64Decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMwy+z8'
        'DwAEKQIoaQgzDAAAAABJRU5ErkJggg==',
      ),
    );
  }
}

Widget _themed(Widget child) {
  return Theme(
    data: NumerTheme.build(seed: Colors.indigo, brightness: Brightness.light),
    child: child,
  );
}
