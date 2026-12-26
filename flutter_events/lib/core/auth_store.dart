import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'cache_store.dart';
import 'host_session.dart';

// the standalone session persists in shared preferences, a host session lives in memory only
class AuthStore {
  AuthStore._();

  static const String _kToken = 'auth_token';
  static const String _kRole = 'auth_role';
  static const String _kFirstName = 'auth_first_name';
  static const String _kUserId = 'auth_user_id';

  // goes with the saved events, it is of the same account
  static const String _kHostProfile = 'cache_host_profile';

  static late SharedPreferences _prefs;
  static final ValueNotifier<int> _sessionRevision = ValueNotifier<int>(0);
  static final ValueNotifier<int> _expiryRevision = ValueNotifier<int>(0);

  static EventsHostSession? _host;
  static bool _hostProfileSaved = false;
  static String? _token;
  static String? _role;
  static String? _firstName;
  static int? _userId;
  static bool _isTelegramLinked = false;

  static ValueListenable<int> get sessionChanges => _sessionRevision;
  static ValueListenable<int> get sessionExpiryChanges => _expiryRevision;

  static Future<void> init() async {
    _prefs = await SharedPreferences.getInstance();
    _token = _prefs.getString(_kToken);
    _role = _prefs.getString(_kRole);
    _firstName = _prefs.getString(_kFirstName);
    _userId = _prefs.getInt(_kUserId);
  }

  static bool get isLoggedIn =>
      _host != null ? _hostProfileSaved : (_token ?? '').isNotEmpty;

  static EventsHostSession? get host => _host;

  static bool get isAdmin => role == 'admin';

  static String? get token => _token;

  static String? get role => _role;

  static String? get firstName => _firstName;

  static int? get userId => _userId;

  static bool get isTelegramLinked => _isTelegramLinked;

  static Future<void> save({
    required String token,
    required String role,
    String? firstName,
    required int userId,
    bool persist = true,
  }) async {
    final normalizedRole = role == 'admin' ? 'admin' : 'user';
    final accessChanged = _userId != userId || _role != normalizedRole;

    // keep a valid token installed while cache cleanup wakes active screens
    _token = token;
    _role = normalizedRole;
    _firstName = firstName;
    _userId = userId;

    if (accessChanged) {
      await Future.wait([_clearPersistedSession(), CacheStore.clearAll()]);
    }
    if (persist) {
      await Future.wait([
        _prefs.setString(_kToken, token),
        _prefs.setString(_kRole, normalizedRole),
        _prefs.setInt(_kUserId, userId),
      ]);
      if (firstName == null) {
        await _prefs.remove(_kFirstName);
      } else {
        await _prefs.setString(_kFirstName, firstName);
      }
    } else {
      await _clearPersistedSession();
    }
    CacheStore.reconnectRealtime();
    _sessionRevision.value++;
  }

  static void useHost(EventsHostSession? host) {
    _host = host;
  }

  static Future<void> saveHost({
    required String role,
    String? firstName,
    required int userId,
    bool isTelegramLinked = false,
  }) async {
    final normalizedRole = role == 'admin' ? 'admin' : 'user';
    _token = null;
    _role = normalizedRole;
    _firstName = firstName;
    _userId = userId;
    _isTelegramLinked = isTelegramLinked;
    _hostProfileSaved = true;

    await Future.wait([
      _clearPersistedSession(),
      CacheStore.claim(_ownerOf(userId, normalizedRole)),
    ]);
    CacheStore.write(_kHostProfile, {
      'account': _host?.accountId,
      'user_id': userId,
      'role': normalizedRole,
      'first_name': firstName,
      'telegram_linked': isTelegramLinked,
    });
    CacheStore.reconnectRealtime();
    _sessionRevision.value++;
  }

  static String _ownerOf(int userId, String role) =>
      '${_host?.accountId}/$userId/$role';

  // who this account was when it was last here, false when the phone does not know
  static bool restoreHost() {
    final saved = CacheStore.readMap(_kHostProfile);
    final userId = saved?['user_id'];
    final role = saved?['role'];
    if (userId is! int ||
        role is! String ||
        saved?['account'] != _host?.accountId ||
        !CacheStore.isOf(_ownerOf(userId, role))) {
      return false;
    }
    _token = null;
    _userId = userId;
    _role = role;
    _firstName = saved?['first_name'] as String?;
    _isTelegramLinked = saved?['telegram_linked'] == true;
    _hostProfileSaved = true;
    return true;
  }

  static Future<void> expireHost() async {
    if (_host == null) return;
    _clearMemory();
    _sessionRevision.value++;
    _expiryRevision.value++;
    await Future.wait([_clearPersistedSession(), CacheStore.clearAll()]);
  }

  static Future<bool> expireIfCurrent(String expiredToken) async {
    if (_token != expiredToken) return false;
    _clearMemory();
    _sessionRevision.value++;
    _expiryRevision.value++;
    await Future.wait([_clearPersistedSession(), CacheStore.clearAll()]);
    return true;
  }

  static Future<void> clear() async {
    _host = null;
    _clearMemory();
    _sessionRevision.value++;
    await Future.wait([_clearPersistedSession(), CacheStore.clearAll()]);
  }

  static void _clearMemory() {
    _hostProfileSaved = false;
    _token = null;
    _role = null;
    _firstName = null;
    _userId = null;
    _isTelegramLinked = false;
  }

  static Future<void> _clearPersistedSession() async {
    await Future.wait([
      _prefs.remove(_kToken),
      _prefs.remove(_kRole),
      _prefs.remove(_kFirstName),
      _prefs.remove(_kUserId),
    ]);
  }
}
