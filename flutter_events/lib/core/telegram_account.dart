import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'exceptions.dart';
import 'host_session.dart';

const _timeout = Duration(seconds: 15);

class TelegramState {
  const TelegramState({required this.isLinked, this.name});

  factory TelegramState.fromJson(Map<String, dynamic> json) => TelegramState(
    isLinked: json['telegram_linked'] == true,
    name: json['telegram_name'] as String?,
  );

  final bool isLinked;

  // the username with its @, else the first name, null from an older server
  final String? name;
}

// the link to telegram for a host whose events feature is not open
class TelegramAccount {
  TelegramAccount({
    required Uri baseUrl,
    required this.session,
    http.Client? client,
  }) : _base = '$baseUrl'.replaceFirst(RegExp(r'/+$'), ''),
       _client = client ?? http.Client();

  final String _base;
  final EventsHostSession session;
  final http.Client _client;

  void close() => _client.close();

  Future<TelegramState> state() async =>
      TelegramState.fromJson(await _send('GET', 'session'));

  // opens the bot, which asks and links
  Future<Uri> requestLink() async {
    final answer = await _send('POST', 'telegram-link');
    final url = answer['url'];
    if (url is! String) throw const ApiException(502, '');
    return Uri.parse(url);
  }

  Future<void> unlink() => _send('DELETE', 'telegram-link');

  // the telegram account that asked in the bot for this link
  Future<TelegramState> offer(String code) async =>
      TelegramState.fromJson(await _send('GET', 'telegram-offers/$code'));

  Future<TelegramState> accept(String code) async =>
      TelegramState.fromJson(await _send('POST', 'telegram-offers/$code'));

  Future<Map<String, dynamic>> _send(String method, String path) async {
    var response = await _try(method, path, false);
    if (response.statusCode == 401 && await session.onSessionExpired()) {
      response = await _try(method, path, true);
    }
    final body = _bodyOf(response);
    final status = response.statusCode;
    if (status >= 200 && status < 300 && body != null) return body;
    final code = body?['code'];
    final name = code is String ? code : null;
    throw switch (status) {
      401 => UnauthorizedException('', code: name),
      403 => ForbiddenException('', code: name),
      404 when body?['detail'] is String => NotFoundException('', code: name),
      409 => ConflictException('', code: name),
      _ => ApiException(status, '', code: name),
    };
  }

  Future<http.Response> _try(String method, String path, bool isAgain) async {
    try {
      final request = http.Request(
        method,
        Uri.parse('$_base/api/flutter/auth/$path'),
      );
      final token = await session.idToken(forceRefresh: isAgain);
      request.headers['Authorization'] = 'Bearer $token';
      return await http.Response.fromStream(
        await _client.send(request).timeout(_timeout),
      ).timeout(_timeout);
    } on http.ClientException {
      throw const NetworkException('');
    } on TimeoutException {
      throw const NetworkException('');
    }
  }

  // a captive portal answers with a page
  static Map<String, dynamic>? _bodyOf(http.Response response) {
    try {
      final body = jsonDecode(response.body);
      return body is Map<String, dynamic> ? body : null;
    } on FormatException {
      return null;
    }
  }
}
