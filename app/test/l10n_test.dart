import 'dart:io';

import 'package:aibudget/l10n/en.dart';
import 'package:aibudget/l10n/kk.dart';
import 'package:aibudget/l10n/l10n.dart';
import 'package:aibudget/main.dart';
import 'package:aibudget/state/auth.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'fixtures.dart';

/// Все ключи tr('…') из исходников приложения (+ фразы месяцев из format.dart).
Set<String> sourceKeys() {
  final pattern = RegExp(r"tr\(\s*'((?:[^'\\]|\\.)*)'", dotAll: true);
  final keys = <String>{};
  for (final f in Directory('lib').listSync(recursive: true).whereType<File>()) {
    if (!f.path.endsWith('.dart') || f.path.contains('${Platform.pathSeparator}l10n${Platform.pathSeparator}')) {
      continue;
    }
    for (final m in pattern.allMatches(f.readAsStringSync())) {
      keys.add(m.group(1)!.replaceAll(r'\n', '\n').replaceAll(r"\'", "'"));
    }
  }
  keys.addAll(RegExp(r"'(в [а-я]+)'").allMatches(File('lib/core/format.dart').readAsStringSync()).map((m) => m.group(1)!));
  return keys;
}

Set<String> placeholders(String s) => RegExp(r'\{\d+\}').allMatches(s).map((m) => m.group(0)!).toSet();

void main() {
  setUpAll(() => initializeDateFormatting());
  tearDown(() => currentLang = AppLang.ru);

  test('у каждой строки интерфейса есть перевод на казахский и английский', () {
    final keys = sourceKeys();
    expect(keys.length, greaterThan(300));
    for (final (name, dict) in [('kk', kkStrings), ('en', enStrings)]) {
      final missing = keys.where((k) => !dict.containsKey(k)).toList()..sort();
      expect(missing, isEmpty, reason: 'нет перевода ($name): ${missing.take(10).join(' | ')}');
      for (final k in keys) {
        expect(placeholders(dict[k]!), placeholders(k), reason: 'подстановки не совпадают ($name): $k');
        expect(dict[k]!.trim(), isNotEmpty, reason: 'пустой перевод ($name): $k');
      }
    }
  });

  test('tr: подстановки и запасной русский', () {
    currentLang = AppLang.en;
    expect(tr('Чек №{0}', [5]), 'Receipt #5');
    expect(tr('строка без перевода'), 'строка без перевода');
    currentLang = AppLang.kk;
    expect(tr('в марте'), 'наурызда');
    expect(AppLang.fromCode('xx'), AppLang.ru);
  });

  testWidgets('переключение языка меняет интерфейс и сохраняется в профиль', (tester) async {
    SharedPreferences.setMockInitialValues({});
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);
    final api = FakeApi(receiptList: [receiptJson()]);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        apiProvider.overrideWithValue(api),
        tokenStorageProvider.overrideWithValue(MemoryTokenStorage('token')),
      ],
      child: const AiBudgetApp(),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Главная'), findsOneWidget);

    await tester.tap(find.byTooltip('Семья и настройки'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('English'));
    await tester.pumpAndSettle();
    expect(find.text('Language'), findsOneWidget);
    expect(api.languages, ['en']);

    await tester.tap(find.text('Қазақша'));
    await tester.pumpAndSettle();
    expect(find.text('Тіл'), findsOneWidget);
    expect((await SharedPreferences.getInstance()).getString('lang'), 'kk');

    await tester.tap(find.byType(BackButton));
    await tester.pumpAndSettle();
    expect(find.text('Басты'), findsOneWidget); // нижняя панель
    expect(find.text('Чектер'), findsOneWidget);
  });

  testWidgets('язык можно выбрать до входа', (tester) async {
    SharedPreferences.setMockInitialValues({});
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
      overrides: [
        apiProvider.overrideWithValue(FakeApi()),
        tokenStorageProvider.overrideWithValue(MemoryTokenStorage()),
      ],
      child: const AiBudgetApp(),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Войти'), findsWidgets);

    await tester.tap(find.byTooltip('Язык'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('English').last);
    await tester.pumpAndSettle();
    expect(find.text('Family budget and nutrition from receipts'), findsOneWidget);
    expect((await SharedPreferences.getInstance()).getString('lang'), 'en');
  });
}
