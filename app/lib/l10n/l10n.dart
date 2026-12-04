/// Локализация: русский (исходный), казахский, английский.
///
/// Ключ перевода — сама русская строка: `tr('Чеки')`. Подстановки — по номерам: `tr('Осталось {0}', [x])`.
/// Нет перевода — показывается русский текст (ничего не ломается). Полноту словарей проверяет тест.
library;

import 'kk.dart';
import 'en.dart';

enum AppLang {
  ru('ru', 'Русский'),
  kk('kk', 'Қазақша'),
  en('en', 'English');

  const AppLang(this.code, this.title);
  final String code;
  final String title;

  static AppLang fromCode(String? code) => values.firstWhere((l) => l.code == code, orElse: () => AppLang.ru);
}

/// Текущий язык. Меняется через languageProvider; приложение при смене перестраивается целиком.
AppLang currentLang = AppLang.ru;

String tr(String ru, [List<Object?> args = const []]) {
  final s = switch (currentLang) {
    AppLang.ru => ru,
    AppLang.kk => kkStrings[ru] ?? ru,
    AppLang.en => enStrings[ru] ?? ru,
  };
  if (args.isEmpty) return s;
  var out = s;
  for (var i = 0; i < args.length; i++) {
    out = out.replaceAll('{$i}', '${args[i] ?? ''}');
  }
  return out;
}

/// Код локали для дат и чисел (intl).
String get localeCode => currentLang.code;
