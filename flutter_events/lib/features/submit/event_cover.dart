import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/api_client.dart';
import '../../core/exceptions.dart';
import '../../l10n/events_strings.dart';

const double _maxSide = 2560;
const _quality = 90;

// the picture of an event, sent on its own before the event is
class EventCover extends ChangeNotifier {
  EventCover({this.savedUrl});

  // of the event that is edited
  final String? savedUrl;
  final _picker = ImagePicker();

  Uint8List? _bytes;
  String? _ref;
  String? _error;
  bool _isUploading = false;
  bool _isRemoved = false;
  bool _isDisposed = false;

  // the answer to an older picture is not about this one
  int _attempt = 0;

  Uint8List? get bytes => _bytes;
  String? get ref => _ref;
  String? get error => _error;
  bool get isUploading => _isUploading;
  String? get shownUrl => _bytes == null && !_isRemoved ? savedUrl : null;
  bool get isEmpty => _bytes == null && shownUrl == null;
  bool get removesSaved => _isRemoved && savedUrl != null && _bytes == null;
  bool get isChanged => _bytes != null || removesSaved;

  // a picture that did not arrive is not left out silently
  bool get hasFailed => _bytes != null && _ref == null && !_isUploading;

  Future<void> pick(ImageSource source) async {
    final strings = EventsL10n.current;
    final Uint8List bytes;
    try {
      final picked = await _picker.pickImage(
        source: source,
        maxWidth: _maxSide,
        maxHeight: _maxSide,
        imageQuality: _quality,
      );
      if (picked == null) return;
      bytes = await picked.readAsBytes();
    } on PlatformException {
      return _fail(strings.coverPickFailed);
    } on StateError {
      // there is no camera
      return _fail(strings.coverPickFailed);
    }
    if (imageTypeOf(bytes) == null) return _fail(strings.coverUnsupported);
    _bytes = bytes;
    _isRemoved = false;
    await upload();
  }

  // from a draft, its first upload is long gone from the server
  Future<void> restore(Uint8List bytes) {
    if (_bytes != null || imageTypeOf(bytes) == null) return Future.value();
    _bytes = bytes;
    _isRemoved = false;
    return upload();
  }

  Future<void> upload() async {
    final bytes = _bytes;
    final type = bytes == null ? null : imageTypeOf(bytes);
    if (bytes == null || type == null) return;
    final attempt = ++_attempt;
    _ref = null;
    _error = null;
    _isUploading = true;
    _notify();
    try {
      final ref = await uploadCover(
        bytes: bytes,
        filename: 'cover.$type',
        contentType: type == 'jpg' ? 'image/jpeg' : 'image/$type',
      );
      if (attempt != _attempt) return;
      _ref = ref;
    } on ApiException catch (error) {
      if (attempt != _attempt) return;
      _error = error.message;
    } on Exception {
      if (attempt != _attempt) return;
      _error = EventsL10n.current.coverUploadFailed;
    }
    _isUploading = false;
    _notify();
  }

  void remove() => _clear(isRemoved: true);

  void reset() => _clear(isRemoved: false);

  void _clear({required bool isRemoved}) {
    _attempt++;
    _bytes = null;
    _ref = null;
    _error = null;
    _isUploading = false;
    _isRemoved = isRemoved;
    _notify();
  }

  void _fail(String message) {
    _error = message;
    _notify();
  }

  void _notify() {
    if (!_isDisposed) notifyListeners();
  }

  @override
  void dispose() {
    _isDisposed = true;
    super.dispose();
  }
}

// by its first bytes, a name says little about a picture
String? imageTypeOf(Uint8List bytes) {
  bool starts(List<int> magic, [int at = 0]) =>
      bytes.length >= at + magic.length &&
      listEquals(bytes.sublist(at, at + magic.length), magic);
  if (starts(const [0xFF, 0xD8, 0xFF])) return 'jpg';
  if (starts(const [0x89, 0x50, 0x4E, 0x47])) return 'png';
  if (starts(const [0x52, 0x49, 0x46, 0x46]) &&
      starts(const [0x57, 0x45, 0x42, 0x50], 8)) {
    return 'webp';
  }
  return null;
}
