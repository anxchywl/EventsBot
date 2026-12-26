import 'package:numer_ui/compat.dart';
import 'package:flutter/material.dart';

import '../core/constants.dart';
import '../l10n/events_strings.dart';

/// Mirrors the backend FlutterEventItem schema.
class EventModel {
  final int id;
  final String publicToken;
  final String title;
  final String description;
  final String eventDate;
  final String eventTime;
  final String? eventEndTime;
  final String location;
  final String category;
  final String organizerName;
  final String status;

  /// Absolute cover URL carrying the backend `?v=<poster_file_id>` version. It is
  /// persisted with the rest of the metadata and rendered through
  /// `EventCoverImage`, which disk-caches the bytes keyed by this URL: an
  /// unchanged cover loads from disk across a full restart (and offline), while a
  /// replaced cover arrives under a new URL and is re-downloaded once. A removed
  /// cover leaves this null and the muted fallback is shown.
  final String? coverUrl;
  final String? itEquipment;
  final String? materials;
  final String? registrationUrl;
  final String? moderationNote;
  final String? submittedAt;

  // the published event an edit belongs to, null from an older server
  final int? parentEventId;

  // what a waiting request says, a decision about an older state is refused
  final String? version;

  // the server leaves notes and equipment out for people who may not see them
  final bool isWhole;

  const EventModel({
    required this.id,
    required this.publicToken,
    required this.title,
    required this.description,
    required this.eventDate,
    required this.eventTime,
    this.eventEndTime,
    required this.location,
    required this.category,
    required this.organizerName,
    required this.status,
    this.coverUrl,
    this.itEquipment,
    this.materials,
    this.registrationUrl,
    this.moderationNote,
    this.submittedAt,
    this.parentEventId,
    this.version,
    this.isWhole = true,
  });

  factory EventModel.fromJson(Map<String, dynamic> json) {
    return EventModel(
      id: json['id'] as int,
      publicToken: json['public_token'] as String,
      title: json['title'] as String,
      description: json['description'] as String,
      eventDate: json['event_date'] as String,
      eventTime: json['event_time'] as String,
      eventEndTime: json['event_end_time'] as String?,
      location: json['location'] as String,
      category: json['category'] as String,
      organizerName: json['organizer_name'] as String,
      status: json['status'] as String,
      coverUrl: _resolveUrl(json['cover_url'] as String?),
      itEquipment: json['it_equipment'] as String?,
      materials: json['materials'] as String?,
      registrationUrl: json['registration_url'] as String?,
      moderationNote: json['moderation_note'] as String?,
      submittedAt: json['submitted_at'] as String?,
      parentEventId: json['parent_event_id'] as int?,
      version: json['version'] as String?,
      isWhole: json.containsKey('moderation_note'),
    );
  }

  // a shared list says nothing about them, what was known before stays
  EventModel withNotesOf(EventModel? known) => isWhole || known == null
      ? this
      : EventModel(
          id: id,
          publicToken: publicToken,
          title: title,
          description: description,
          eventDate: eventDate,
          eventTime: eventTime,
          eventEndTime: eventEndTime,
          location: location,
          category: category,
          organizerName: organizerName,
          status: status,
          coverUrl: coverUrl,
          itEquipment: known.itEquipment,
          materials: known.materials,
          registrationUrl: registrationUrl,
          moderationNote: known.moderationNote,
          submittedAt: submittedAt,
          parentEventId: parentEventId,
          version: known.version,
          isWhole: known.isWhole,
        );

  /// Serialises back to the same JSON shape [fromJson] consumes, so a cached
  /// event round-trips through SharedPreferences. [coverUrl] is stored already
  /// resolved to an absolute URL; [_resolveUrl] leaves `http…` values untouched
  /// on the way back in, so the round-trip is stable.
  Map<String, dynamic> toJson() => {
    'id': id,
    'public_token': publicToken,
    'title': title,
    'description': description,
    'event_date': eventDate,
    'event_time': eventTime,
    'event_end_time': eventEndTime,
    'location': location,
    'category': category,
    'organizer_name': organizerName,
    'status': status,
    'cover_url': coverUrl,
    'it_equipment': itEquipment,
    'materials': materials,
    'registration_url': registrationUrl,
    if (isWhole) 'moderation_note': moderationNote,
    'submitted_at': submittedAt,
    'parent_event_id': parentEventId,
    'version': version,
  };

  bool get isApproved => status == 'approved';

  bool get isPending => status == 'pending';

  bool get isNeedsChanges => status == 'needs_changes';

  bool get isResubmitted => status == 'resubmitted';

  // the creator or a coordinator still has to act on it
  bool get isUndecided => isPending || isNeedsChanges || isResubmitted;

  bool get canCreatorCancel =>
      status == 'pending' ||
      status == 'approved' ||
      status == 'needs_changes' ||
      status == 'resubmitted';

  bool get canCreatorDelete => status == 'cancelled' || status == 'rejected';

  String get statusLabel {
    switch (status) {
      case 'approved':
        return EventsL10n.current.approvedLabel;
      case 'pending':
        return EventsL10n.current.pendingLabel;
      case 'needs_changes':
        return EventsL10n.current.needsChangesLabel;
      case 'resubmitted':
        return EventsL10n.current.resubmitted;
      case 'rejected':
        return EventsL10n.current.rejectedLabel;
      case 'cancelled':
        return EventsL10n.current.cancelledLabel;
      case 'archived':
        return EventsL10n.current.archivedLabel;
      default:
        return status;
    }
  }

  static String? _resolveUrl(String? url) {
    if (url == null) return null;
    if (url.startsWith('http')) return url;
    return '${EventsApi.baseUrl}$url';
  }

  NumerStatusTone get statusTone => switch (status) {
    'approved' => NumerStatusTone.positive,
    'needs_changes' => NumerStatusTone.caution,
    'rejected' => NumerStatusTone.negative,
    _ => NumerStatusTone.neutral,
  };

  Color statusColor(BuildContext context) {
    switch (status) {
      case 'approved':
        return AppColors.of(context).success;
      case 'pending':
        return AppColors.of(context).grey;
      case 'needs_changes':
        return AppColors.of(context).warning;
      case 'resubmitted':
        return AppColors.of(context).primary;
      case 'rejected':
        return AppColors.of(context).error;
      case 'cancelled':
      case 'archived':
        return AppColors.of(context).grey;
      default:
        return AppColors.of(context).grey;
    }
  }
}
