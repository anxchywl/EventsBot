import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'dart_literals.dart';

final _uiArgument = RegExp(
  r'\bText\(|\b_showMessage\(|\b(?:hintText|labelText|tooltip|message|semanticsLabel|'
  r'text|title|label|hint|actionText|loadingHint|description|emptyStateTitle|valueLabel):',
);

final _validatorReturn = RegExp(r'\breturn\b');

void main() {
  final allowed = File('test/no_literals_allow.txt').readAsLinesSync().toSet();

  test('no user-facing string literal is written in dart', () {
    final found = <String>[];
    final files = Directory('lib')
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'))
        .where((file) => !file.path.startsWith('lib/l10n/generated/'));
    for (final file in files) {
      final source = file.readAsStringSync();
      final literals = [
        ...literalArguments(source, _uiArgument),
        if (file.path.endsWith('event_form_validation.dart'))
          ...literalArguments(source, _validatorReturn),
      ];
      for (final literal in literals) {
        if (literal.isEmpty || allowed.contains(literal)) continue;
        found.add('${file.path}: $literal');
      }
    }
    expect(found, isEmpty);
  });

  test('the scan sees direct, conditional and multiline literals', () {
    const source = '''
      // Text('in a comment')
      final a = Text('direct');
      final b = Text(
        flag ? 'first' : "second",
      );
      final c = Field(hintText: value ?? 'fallback', other: 'ignored');
      final d = Text(strings.days('3'));
      final e = 'Text(inside a string)';
      final f = Text('\${row['key']} reviews');
      _showMessage('snack');
      final g = Button(actionText: 'act', loadingHint: 'wait', valueLabel: 'unit');
      final h = Sheet(description: 'about', emptyStateTitle: 'none');
    ''';
    expect(literalArguments(source, _uiArgument), [
      'direct',
      'first',
      'second',
      'fallback',
      r"${row['key']} reviews",
      'snack',
      'act',
      'wait',
      'unit',
      'about',
      'none',
    ]);
  });

  test('the scan sees literals returned from a validator', () {
    const source = "String? check() { return 'Bad value'; }";
    expect(literalArguments(source, _validatorReturn), ['Bad value']);
  });
}
