import 'package:flutter/material.dart';

@immutable
class AppCalendarEvent {
  const AppCalendarEvent({
    required this.id,
    required this.title,
    required this.date,
    this.subtitle,
    this.time,
    this.endTime,
    this.muted = false,
    this.metadata,
  });

  final String id;
  final String title;
  final String? subtitle;

  // only the day counts, [time] orders events within it
  final DateTime date;
  final TimeOfDay? time;
  final TimeOfDay? endTime;

  // a muted event is drawn in the secondary colour instead of the accent
  final bool muted;
  final Object? metadata;
}
