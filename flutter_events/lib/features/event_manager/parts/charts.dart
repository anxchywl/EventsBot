part of '../event_manager_screen.dart';

/// Minimal sparkline for the views-over-time series. Renders a clean zero
/// baseline when every point is 0 (no data yet) rather than an empty box.
class _Sparkline extends StatelessWidget {
  const _Sparkline({required this.points});

  final List<TrendPoint> points;

  @override
  Widget build(BuildContext context) {
    return CustomPaint(
      size: Size.infinite,
      painter: _SparklinePainter(points, AppColors.of(context).primary),
    );
  }
}

class _SparklinePainter extends CustomPainter {
  _SparklinePainter(this.points, this.color);

  final List<TrendPoint> points;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    if (points.length < 2) return;
    final maxValue = points
        .map((p) => p.count)
        .fold<int>(0, (a, b) => a > b ? a : b);
    final dx = size.width / (points.length - 1);
    final baseline = size.height - 1;

    final linePaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..strokeCap = StrokeCap.round
      ..color = color;

    double yFor(int value) {
      if (maxValue == 0) return baseline;
      return baseline - (value / maxValue) * (size.height - 2);
    }

    final path = Path();
    for (var i = 0; i < points.length; i++) {
      final x = dx * i;
      final y = yFor(points[i].count);
      if (i == 0) {
        path.moveTo(x, y);
      } else {
        path.lineTo(x, y);
      }
    }
    canvas.drawPath(path, linePaint);
  }

  @override
  bool shouldRepaint(_SparklinePainter oldDelegate) =>
      oldDelegate.points != points || oldDelegate.color != color;
}

class _DonutSegment {
  const _DonutSegment({required this.value, required this.color});

  final int value;
  final Color color;
}

class _DonutPainter extends CustomPainter {
  const _DonutPainter({required this.track, required this.segments});

  final Color track;
  final List<_DonutSegment> segments;

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = size.width * 0.12;
    final rect = Offset.zero & size;
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke
      ..strokeCap = StrokeCap.round
      ..color = track;
    canvas.drawArc(rect.deflate(stroke / 2), 0, 6.28318, false, paint);
    final total = segments.fold<int>(0, (sum, segment) => sum + segment.value);
    if (total <= 0) return;

    var start = -1.5708;
    for (final segment in segments) {
      if (segment.value <= 0) continue;
      final sweep = 6.28318 * (segment.value / total);
      paint.color = segment.color;
      canvas.drawArc(rect.deflate(stroke / 2), start, sweep, false, paint);
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(_DonutPainter oldDelegate) {
    if (oldDelegate.track != track) return true;
    if (oldDelegate.segments.length != segments.length) return true;
    for (var i = 0; i < segments.length; i++) {
      if (oldDelegate.segments[i].value != segments[i].value ||
          oldDelegate.segments[i].color != segments[i].color) {
        return true;
      }
    }
    return false;
  }
}

// ── Formatting helpers ───────────────────────────────────────────────────────

String _compact(int value) {
  if (value >= 1000000) {
    return EventsL10n.current.compactMillions(formatDecimal(value / 1000000));
  }
  if (value >= 1000) {
    return EventsL10n.current.compactThousands(formatDecimal(value / 1000));
  }
  return '$value';
}

String _humanDuration(double? seconds) {
  if (seconds == null) return '—';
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
