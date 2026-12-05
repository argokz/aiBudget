import 'package:aibudget/main.dart';
import 'package:aibudget/state/auth.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'fixtures.dart';

Widget app(FakeApi api, MemoryTokenStorage storage) => ProviderScope(
      overrides: [
        apiProvider.overrideWithValue(api),
        tokenStorageProvider.overrideWithValue(storage),
      ],
      child: const AiBudgetApp(),
    );

void main() {
  setUpAll(() => initializeDateFormatting('ru'));

  testWidgets('без токена — экран входа; неверный пароль показывает ошибку, верный — ленту чеков',
      (tester) async {
    final api = FakeApi(receiptList: [receiptJson()]);
    final storage = MemoryTokenStorage();
    await tester.pumpWidget(app(api, storage));
    await tester.pumpAndSettle();

    expect(find.text('Войти'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).at(0), 'a@b.kz');
    await tester.enterText(find.byType(TextFormField).at(1), 'wrong-pass');
    await tester.tap(find.text('Войти'));
    await tester.pumpAndSettle();
    expect(find.text('Неверный email или пароль'), findsOneWidget);

    await tester.enterText(find.byType(TextFormField).at(1), 'password123');
    await tester.tap(find.text('Войти'));
    await tester.pumpAndSettle();

    expect(storage.token, 'token');
    // главная: название семьи, траты месяца, последние чеки
    expect(find.text('Семья'), findsWidgets);
    expect(find.textContaining('Потрачено'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('Magnum'), 300, scrollable: find.byType(Scrollable).first);
    expect(find.text('Magnum'), findsOneWidget);
    expect(find.text('4\u00a0370 ₸'), findsWidgets);
  });

  testWidgets('на широком экране расходы и чеки слева, отчёт справа', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1100, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final api = FakeApi(receiptList: [receiptJson()]);
    await tester.pumpWidget(app(api, MemoryTokenStorage('token')));
    await tester.pumpAndSettle();

    final receipt = tester.getCenter(find.text('Magnum'));
    final report = tester.getCenter(find.text('Отчёт'));
    expect(receipt.dx, lessThan(report.dx));
    expect(tester.takeException(), isNull);
  });

  testWidgets('карточка чека: позиции, КБЖУ, пометки', (tester) async {
    final api = FakeApi(receiptList: [receiptJson()..['source'] = 'qr']);
    await tester.pumpWidget(app(api, MemoryTokenStorage('token')));
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(find.text('Magnum'), 300, scrollable: find.byType(Scrollable).first);
    await tester.tap(find.text('Magnum'));
    await tester.pumpAndSettle();

    expect(find.text('Чек №5'), findsOneWidget);
    expect(find.text('Молоко 3.2% 1 л'), findsOneWidget);
    expect(find.textContaining('спонтанно'), findsOneWidget);
    expect(find.textContaining('вредно'), findsOneWidget);
    // 2 л молока (1160 ккал) + 170 г шоколада (918 ккал)
    expect(find.text('Данные фискального сервиса'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('2078'), 240);
    expect(find.text('2078'), findsOneWidget);
  });

  testWidgets('аналитика: итоги и категории', (tester) async {
    final api = FakeApi(receiptList: [receiptJson()]);
    await tester.pumpWidget(app(api, MemoryTokenStorage('token')));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Аналитика')); // быстрое действие на главной
    await tester.pumpAndSettle();

    expect(find.text('Потрачено'), findsOneWidget);
    expect(find.text('Продукты'), findsOneWidget);
    expect(find.text('Подарки'), findsOneWidget);
    expect(find.textContaining('Спонтанно'), findsOneWidget);
  });

  testWidgets('чек с ошибкой показывает причину', (tester) async {
    final failed = receiptJson(status: 'failed', id: 7)
      ..['error'] = 'На фото не найден кассовый чек'
      ..['items'] = <Map<String, dynamic>>[]
      ..['store'] = null;
    final api = FakeApi(receiptList: [failed]);
    await tester.pumpWidget(app(api, MemoryTokenStorage('token')));
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(find.text('Ошибка'), 300, scrollable: find.byType(Scrollable).first);
    expect(find.text('Ошибка'), findsOneWidget);
    await tester.tap(find.text('Чек №7'));
    await tester.pumpAndSettle();
    expect(find.text('На фото не найден кассовый чек'), findsOneWidget);
  });

  testWidgets('лента фильтрует чеки по статусу и ищет по номеру', (tester) async {
    final failed = receiptJson(status: 'failed', id: 7)..['store'] = null;
    final api = FakeApi(receiptList: [receiptJson(), failed]);
    await tester.pumpWidget(app(api, MemoryTokenStorage('token')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Чеки').last);
    await tester.pumpAndSettle();

    await tester.tap(find.text('Проверить · 1'));
    await tester.pumpAndSettle();
    expect(find.text('Чек №7'), findsOneWidget);
    expect(find.text('Magnum'), findsNothing);

    await tester.tap(find.byTooltip('Найти чек'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '№5');
    await tester.pump(const Duration(milliseconds: 250));
    await tester.pumpAndSettle();
    expect(find.text('Чеки не найдены'), findsOneWidget);

    await tester.tap(find.text('Проверить · 1'));
    await tester.pumpAndSettle();
    expect(find.text('Magnum'), findsOneWidget);
    expect(find.text('Чек №7'), findsNothing);
  });
}
