import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

// what the draft does to the picture
enum DraftCover { chosen, removed }

class EventDraft {
  const EventDraft({
    required this.userId,
    required this.clientRequestId,
    required this.updatedAt,
    required this.title,
    required this.description,
    required this.organizer,
    required this.location,
    required this.registrationUrl,
    required this.itEquipment,
    required this.materials,
    this.eventDate,
    this.startTime,
    this.endTime,
    this.categoryName,
    this.eventId,
    this.base,
    this.cover,
  });

  final int userId;

  // the event it changes and how that looked, null for a new one
  final int? eventId;
  final String? base;
  final DraftCover? cover;
  final String clientRequestId;
  final DateTime updatedAt;
  final String title;
  final String description;
  final String organizer;
  final String location;
  final String registrationUrl;
  final String itEquipment;
  final String materials;
  final String? eventDate;
  final String? startTime;
  final String? endTime;
  final String? categoryName;

  Map<String, dynamic> toJson() => {
    'user_id': userId,
    'client_request_id': clientRequestId,
    'updated_at': updatedAt.toUtc().toIso8601String(),
    'title': title,
    'description': description,
    'organizer': organizer,
    'location': location,
    'registration_url': registrationUrl,
    'it_equipment': itEquipment,
    'materials': materials,
    'event_date': eventDate,
    'start_time': startTime,
    'end_time': endTime,
    'category_name': categoryName,
    'event_id': eventId,
    'base': base,
    'cover': cover?.name,
  };

  static EventDraft? fromJson(Map<String, dynamic> json) {
    final userId = json['user_id'];
    final requestId = json['client_request_id'];
    final updatedAt = DateTime.tryParse(json['updated_at'] as String? ?? '');
    if (userId is! int || requestId is! String || updatedAt == null) {
      return null;
    }

    return EventDraft(
      userId: userId,
      clientRequestId: requestId,
      updatedAt: updatedAt,
      title: json['title'] as String? ?? '',
      description: json['description'] as String? ?? '',
      organizer: json['organizer'] as String? ?? '',
      location: json['location'] as String? ?? '',
      registrationUrl: json['registration_url'] as String? ?? '',
      itEquipment: json['it_equipment'] as String? ?? '',
      materials: json['materials'] as String? ?? '',
      eventDate: json['event_date'] as String?,
      startTime: json['start_time'] as String?,
      endTime: json['end_time'] as String?,
      categoryName: json['category_name'] as String?,
      eventId: json['event_id'] as int?,
      base: json['base'] as String?,
      cover: DraftCover.values.asNameMap()[json['cover']],
    );
  }
}

class EventDraftStore {
  EventDraftStore._();

  static const Duration retention = Duration(days: 7);
  static const String _prefix = 'event_create_draft_';

  static Future<EventDraft?> load(
    int userId, {
    int? eventId,
    DateTime? now,
  }) async {
    final prefs = await SharedPreferences.getInstance();
    final key = _key(userId, eventId);
    final raw = prefs.getString(key);
    if (raw == null) return null;

    try {
      final draft = EventDraft.fromJson(
        jsonDecode(raw) as Map<String, dynamic>,
      );
      final expired =
          draft == null ||
          draft.userId != userId ||
          (now ?? DateTime.now()).difference(draft.updatedAt) > retention;
      if (expired) {
        await clear(userId, eventId: eventId);
        return null;
      }
      return draft;
    } on FormatException {
      await prefs.remove(key);
      return null;
    } on TypeError {
      await prefs.remove(key);
      return null;
    }
  }

  static Future<void> save(EventDraft draft) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      _key(draft.userId, draft.eventId),
      jsonEncode(draft.toJson()),
    );
  }

  static Future<void> clear(int userId, {int? eventId}) async {
    final prefs = await SharedPreferences.getInstance();
    final key = _key(userId, eventId);
    final hasPicture = prefs.getString(key)?.contains(_picture) ?? false;
    await prefs.remove(key);
    if (hasPicture) await savePicture(null, userId, eventId: eventId);
  }

  static final _picture = '"cover":"${DraftCover.chosen.name}"';

  // null when it cannot be read, the draft is worth keeping without it
  static Future<Uint8List?> loadPicture(int userId, {int? eventId}) async {
    try {
      return await (await _file(userId, eventId)).readAsBytes();
    } on FileSystemException {
      return null;
    } on MissingPlatformDirectoryException {
      return null;
    }
  }

  static Future<void> savePicture(
    Uint8List? bytes,
    int userId, {
    int? eventId,
  }) async {
    try {
      final file = await _file(userId, eventId);
      if (bytes != null) {
        await file.parent.create(recursive: true);
        await file.writeAsBytes(bytes, flush: true);
      } else if (file.existsSync()) {
        await file.delete();
      }
    } on FileSystemException {
      return;
    } on MissingPlatformDirectoryException {
      return;
    }
  }

  static Future<File> _file(int userId, int? eventId) async => File(
    '${(await getApplicationSupportDirectory()).path}'
    '/event_drafts/${_key(userId, eventId)}',
  );

  static String _key(int userId, int? eventId) =>
      eventId == null ? '$_prefix$userId' : '$_prefix${userId}_$eventId';
}
