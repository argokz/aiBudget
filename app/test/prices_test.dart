import 'package:aibudget/main.dart';
import 'package:aibudget/models/models.dart';
import 'package:aibudget/state/auth.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'fixtures.dart';

Future<FakeApi> boot(WidgetTester tester) async {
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
  return api;
}

void main() {
  setUpAll(() => initializeDateFormatting('ru'));

  test('модели цен', () {
    final o = StoreOffer.fromJson({
      'store_id': 1, 'store_name': 'Small', 'address': null, 'lat': 43.2, 'lon': 76.9, 'price': '600.00',
      'last_seen': '2026-11-30T10:00:00Z', 'source': 'community', 'observations': 0, 'distance_km': 1.5,
    });
    expect(o.mine, isFalse);
    expect(o.price, 600);
    expect(o.distanceKm, 1.5);
  });

  testWidgets('главная: «можно экономить» ведёт на сравнение цен товара', (tester) async {
    await boot(tester);
    expect(find.textContaining('Можно экономить ~200'), findsOneWidget);
    expect(find.text('в Small на 10% дешевле'), findsOneWidget);

    await Scrollable.ensureVisible(tester.element(find.text('Молоко 3.2% 1 л')), alignment: 0.5);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Молоко 3.2% 1 л'));
    await tester.pumpAndSettle();
    expect(find.text('Где дешевле'), findsOneWidget);
    expect(find.textContaining('Разница до 21%'), findsOneWidget); // (700-550)/700
    expect(find.byIcon(Icons.thumb_up_alt_outlined), findsOneWidget); // самый дешёвый — Galmart
    expect(find.textContaining('по данным других семей'), findsOneWidget);
    expect(find.text('Сколько платили вы'), findsOneWidget);
    expect(find.textContaining('не меньше 3 разных семей'), findsOneWidget);
  });

  testWidgets('карточка чека: позиция → «Где дешевле»', (tester) async {
    await boot(tester);
    await tester.scrollUntilVisible(find.text('Magnum'), 300, scrollable: find.byType(Scrollable).first);
    await tester.tap(find.text('Magnum'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Молоко 3.2% 1 л'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Где дешевле'));
    await tester.pumpAndSettle();
    expect(find.text('Сколько платили вы'), findsOneWidget);
  });

  testWidgets('список покупок: подсказка, где дешевле', (tester) async {
    await boot(tester);
    await tester.tap(find.text('Деньги'));
    await tester.pumpAndSettle();
    expect(find.text('Дешевле: в Small — 600 ₸ (вы платили ~667 ₸)'), findsOneWidget);
  });
}
