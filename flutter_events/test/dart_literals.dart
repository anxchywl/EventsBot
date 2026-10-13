// string literals that start at bracket depth zero of the expression after a trigger
List<String> literalArguments(String source, RegExp trigger) {
  final code = StringBuffer();
  final literals = <int, ({String text, int end})>{};
  var index = 0;
  while (index < source.length) {
    if (source.startsWith('//', index)) {
      final end = source.indexOf('\n', index);
      final stop = end < 0 ? source.length : end;
      code.write(' ' * (stop - index));
      index = stop;
    } else if (source[index] == "'" || source[index] == '"') {
      final end = _stringEnd(source, index);
      final quote = source.startsWith(source[index] * 3, index) ? 3 : 1;
      literals[index] = (
        text: source.substring(index + quote, end - quote),
        end: end,
      );
      code.write('_' * (end - index));
      index = end;
    } else {
      code.write(source[index]);
      index++;
    }
  }

  final found = <String>[];
  for (final match in trigger.allMatches(code.toString())) {
    var depth = 0;
    var position = match.end;
    while (position < source.length) {
      final literal = literals[position];
      if (literal != null) {
        if (depth == 0) found.add(literal.text);
        position = literal.end;
        continue;
      }
      final char = source[position];
      if ('([{'.contains(char)) depth++;
      if (')]}'.contains(char)) depth--;
      if (depth < 0 || (depth == 0 && (char == ',' || char == ';'))) break;
      position++;
    }
  }
  return found;
}

int _stringEnd(String source, int start) {
  final raw = start > 0 && source[start - 1] == 'r';
  final quote = source.startsWith(source[start] * 3, start)
      ? source[start] * 3
      : source[start];
  var index = start + quote.length;
  while (index < source.length) {
    if (source.startsWith(quote, index)) return index + quote.length;
    if (!raw && source[index] == r'\') {
      index += 2;
    } else if (!raw && source.startsWith(r'${', index)) {
      index = _interpolationEnd(source, index + 2);
    } else {
      index++;
    }
  }
  throw FormatException('unterminated string', source, start);
}

int _interpolationEnd(String source, int start) {
  var depth = 1;
  var index = start;
  while (index < source.length) {
    final char = source[index];
    if (char == "'" || char == '"') {
      index = _stringEnd(source, index);
      continue;
    }
    if (char == '{') depth++;
    if (char == '}') depth--;
    index++;
    if (depth == 0) return index;
  }
  throw FormatException('unterminated interpolation', source, start);
}
