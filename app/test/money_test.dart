import 'package:aibudget/main.dart';
import 'package:aibudget/models/models.dart';
import 'package:aibudget/state/auth.dart';
import 'package:aibudget/core/format.dart';
import 'package:aibudget/ui/money/dialogs.dart';
import 'package:aibudget/ui/money/wishlist_tab.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'fixtures.dart';

Future<FakeApi> openMoney(WidgetTester tester, {String tab = 'Лимиты'}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.5;
  addTearDown(tester.view.reset);
  final api = FakeApi();
  await tester.pumpWidget(ProviderScope(
    overrides: [
      apiProvider.overrideWithValue(api),
      tokenStorageProvider.overrideWithValue(MemoryTokenStorage('token')),
    ],
    child: const AiBudgetApp(),
  ));
  await tester.pumpAndSettle();
  await tester.tap(find.text('Деньги'));
  await tester.pumpAndSettle();
  if (tab != 'Список') {
    await tester.ensureVisible(find.text(tab));
    await tester.pumpAndSettle();
    await tester.tap(find.text(tab));
    await tester.pumpAndSettle();
  }
  return api;
}

void main() {
  setUpAll(() => initializeDateFormatting('ru'));

  test('модели денег', () {
    final b = Budgets.fromJson({
      'month': '2026-12',
      'budgets': [budgetJson(1, 'Продукты', 1, limit: '80000', spent: '70000', level: 'warning', percent: 87.5)],
    });
    expect(b.items.single.level, BudgetLevel.warning);
    expect(b.items.single.remaining, 10000);
    final g = Goal.fromJson(goalJson());
    expect(g.deadline, DateTime(2027, 6, 1));
    expect(g.monthlyNeeded, 66667);
    final w = Wish.fromJson(wishJson(1, 'x', '100', createdHoursAgo: 2));
    expect(w.isReady(DateTime.now()), isFalse);
    expect(Wish.fromJson(wishJson(1, 'x', '100', createdHoursAgo: 30)).isReady(DateTime.now()), isTrue);
  });

  test('ввод суммы и таймер', () {
    expect(parseAmount('12 500,50'), 12500.5);
    expect(parseAmount('abc'), isNull);
    expect(waitText(const Duration(hours: 50)), 'подумать ещё 2 д 2 ч');
    expect(waitText(const Duration(hours: 5, minutes: 10)), 'подумать ещё 5 ч');
    expect(waitText(const Duration(minutes: 0)), 'подумать ещё 1 мин');
    expect(monthYearIn(DateTime(2027, 3, 1)), 'в марте 2027');
    expect(money(8289.48, 'KZT', round: true), '8\u00a0289 ₸');
  });

  testWidgets('лимиты: проценты, перерасход и прогноз', (tester) async {
    await openMoney(tester);
    expect(find.text('Декабрь 2026'), findsOneWidget);
    expect(find.text('Продукты'), findsOneWidget);
    expect(find.text('88%'), findsOneWidget);
    expect(find.textContaining('При таком темпе'), findsOneWidget);
    expect(find.textContaining('Перерасход'), findsOneWidget);
    expect(find.text('Лимит'), findsOneWidget); // владелец может добавлять
  });

  testWidgets('копилка: план и пополнение', (tester) async {
    final api = await openMoney(tester, tab: 'Копилки');
    expect(find.text('Отпуск'), findsOneWidget);
    expect(find.textContaining('в месяц, чтобы успеть'), findsOneWidget);

    await tester.tap(find.text('Пополнить'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField), '15 000');
    await tester.tap(find.text('Отложить'));
    await tester.pumpAndSettle();
    expect(api.contributions, [(7, 15000.0)]);
  });

  testWidgets('желания: таймер, отказ уходит в копилку', (tester) async {
    final api = await openMoney(tester, tab: 'Хочу купить');
    expect(find.textContaining('Сэкономлено отказами'), findsOneWidget);
    expect(find.textContaining('подумать ещё'), findsOneWidget); // наушники ещё «остывают»
    expect(find.text('Время подумать прошло — решайте'), findsOneWidget); // кроссовки
    expect(find.text('Передумали'), findsOneWidget); // кофемашина в «Решено»

    await tester.tap(find.text('Передумал').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('🏖 Отпуск'));
    await tester.pumpAndSettle();
    expect(api.decisions, [(1, WishDecision.refused, 7)]);
  });

  testWidgets('список покупок: добавить через запятую, вычеркнуть, ссылка на чек', (tester) async {
    final api = await openMoney(tester, tab: 'Список');
    expect(find.text('молоко'), findsOneWidget);
    expect(find.text('найдено в чеке №5'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'яйца, сыр');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(api.shopping.map((s) => s.title), containsAll(['яйца', 'сыр']));
    expect(find.text('сыр'), findsOneWidget);

    await tester.tap(find.text('молоко'));
    await tester.pumpAndSettle();
    expect(api.shopping.first.checked, isTrue);
  });

  testWidgets('остаток лимита уходит в копилку', (tester) async {
    final api = await openMoney(tester);
    expect(find.text('В ноябре вы уложились в лимит'), findsOneWidget);
    await tester.tap(find.text('В копилку'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('🏖 Отпуск'));
    await tester.pumpAndSettle();
    expect(api.transfers, [('2026-11', 7)]);
    expect(find.text('В ноябре вы уложились в лимит'), findsNothing);
  });

  testWidgets('отчёт недели: сформировать и раскрыть', (tester) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);
    final api = FakeApi();
    await tester.pumpWidget(ProviderScope(
      overrides: [
        apiProvider.overrideWithValue(api),
        tokenStorageProvider.overrideWithValue(MemoryTokenStorage('token')),
      ],
      child: const AiBudgetApp(),
    ));
    await tester.pumpAndSettle();
    // отчёт недели — на главной
    final reportButton = find.widgetWithText(FilledButton, 'Отчёт');
    await Scrollable.ensureVisible(tester.element(reportButton), alignment: 0.5);
    await tester.pumpAndSettle();
    await tester.tap(reportButton);
    await tester.pumpAndSettle();
    expect(api.reportCalls, 1);
    expect(find.text('Сладкое подорожало вашему бюджету'), findsOneWidget);
    expect(find.text('≈ 6 000 ₸ в месяц'.replaceAll(' 000', '\u00a0000')), findsOneWidget);
    expect(find.text('Совет: Составляйте список.'), findsOneWidget);

    await Scrollable.ensureVisible(tester.element(find.text('Аналитика')), alignment: 0.5);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Аналитика'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Не по списку'), findsOneWidget);
  });
}
