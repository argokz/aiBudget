import 'package:aibudget/main.dart';
import 'package:aibudget/models/models.dart';
import 'package:aibudget/state/auth.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'fixtures.dart';

Future<FakeApi> openHealth(WidgetTester tester, {String? tab}) async {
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
  await tester.tap(find.text('Здоровье'));
  await tester.pumpAndSettle();
  if (tab != null) {
    await tester.tap(find.text(tab));
    await tester.pumpAndSettle();
  }
  return api;
}

void main() {
  setUpAll(() => initializeDateFormatting('ru'));

  test('модели здоровья', () {
    final t = Targets.fromJson({
      'ready': true, 'missing': <String>[], 'age': 34, 'weight_kg': 72, 'bmi': 26.4, 'bmi_category': 'избыточный вес',
      'bmr': 1420, 'tdee': 1953, 'goal': 'lose', 'kcal': 1560, 'protein_g': 115, 'fat_g': 52, 'carbs_g': 158,
      'weeks_to_target': 34, 'warnings': <String>[], 'disclaimer': 'x',
    });
    expect(t.kcal, 1560);
    expect(t.goal, WeightGoal.lose);
    expect(ActivityLevel.parse('very_active'), ActivityLevel.veryActive);
    final e = FoodEntry.fromJson({'id': 1, 'day': '2026-12-03', 'meal': 'lunch', 'title': 'Плов', 'grams': 350,
      'kcal': 600, 'protein_g': 20, 'fat_g': 25, 'carbs_g': 70, 'source': 'ai', 'created_at': '2026-12-03T08:00:00Z'});
    expect(e.meal.title, 'Обед');
  });

  testWidgets('дневник: норма, запись по описанию с подтверждением', (tester) async {
    final api = await openHealth(tester);
    expect(find.text('Сегодня'), findsOneWidget);
    expect(find.text('300'), findsOneWidget); // съедено
    expect(find.text('из 1560'), findsOneWidget);
    expect(find.text('Овсянка'), findsOneWidget);

    await tester.tap(find.text('Записать'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Описать словами'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'плов и чай');
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();

    expect(find.text('≈ 640 ккал'), findsOneWidget);
    // половина порции плова → калории пересчитываются пропорционально
    await tester.enterText(find.byType(TextField).first, '175');
    await tester.pumpAndSettle();
    expect(find.text('≈ 340 ккал'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Записать'));
    await tester.pumpAndSettle();

    expect(api.food.map((f) => f.title), ['Овсянка', 'Плов', 'Чай с сахаром']);
    expect(api.food[1].kcal, 300);
    expect(find.text('Обед'), findsOneWidget);
  });

  testWidgets('профиль: норма, предупреждения, график, сохранение', (tester) async {
    final api = await openHealth(tester, tab: 'Профиль');
    expect(find.text('1560 ккал в день'), findsOneWidget);
    expect(find.textContaining('Темп снижен'), findsOneWidget);
    expect(find.textContaining('не медицинская рекомендация'), findsOneWidget);
    expect(find.text('72.0 кг'), findsOneWidget);

    await tester.dragUntilVisible(find.text('Сохранить'), find.byType(ListView).last, const Offset(0, -300));
    await tester.drag(find.byType(ListView).last, const Offset(0, -200));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Сохранить'));
    await tester.pumpAndSettle();
    expect(api.savedProfiles.single['goal'], 'lose');
    expect(api.savedProfiles.single['activity'], 'light');
    expect(api.savedProfiles.single['height_cm'], 165);
  });

  testWidgets('рецепты из купленного', (tester) async {
    final api = await openHealth(tester, tab: 'Рецепты');
    expect(find.textContaining('из 12 продуктов'), findsOneWidget);
    await tester.tap(find.text('Подобрать рецепты'));
    await tester.pumpAndSettle();
    expect(api.recipeCalls, greaterThanOrEqualTo(1));
    expect(find.text('Курица с гречкой'), findsOneWidget);
    await tester.tap(find.text('Курица с гречкой'));
    await tester.pumpAndSettle();
    expect(find.text('🛒 Докупить: лук'), findsOneWidget);
    expect(find.text('1. Отварить гречку'), findsOneWidget);
  });
}
