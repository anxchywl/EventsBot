import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _arb(String language) =>
    jsonDecode(File('lib/l10n/arb/events_$language.arb').readAsStringSync())
        as Map<String, dynamic>;

Set<String> _keys(Map<String, dynamic> arb) =>
    arb.keys.where((key) => !key.startsWith('@')).toSet();

Set<String> _placeholders(String value) => RegExp(
  r'\{(\w+)(?=\}|, *(?:plural|select))',
).allMatches(value).map((match) => match[1]!).toSet();

void main() {
  final arbs = {
    for (final language in ['en', 'ru', 'kk']) language: _arb(language),
  };
  final template = arbs['en']!;

  test('the three arb files have the same keys', () {
    expect(_keys(arbs['ru']!), _keys(template));
    expect(_keys(arbs['kk']!), _keys(template));
  });

  test('every placeholder of a key appears in all three values', () {
    for (final key in _keys(template)) {
      final metadata = template['@$key'] as Map<String, dynamic>?;
      final declared =
          (metadata?['placeholders'] as Map<String, dynamic>?)?.keys.toSet() ??
          <String>{};
      for (final MapEntry(key: language, value: arb) in arbs.entries) {
        expect(
          _placeholders(arb[key] as String),
          declared,
          reason: '$key in $language',
        );
      }
    }
  });
}
