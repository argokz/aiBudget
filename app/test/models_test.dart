import 'package:aibudget/core/format.dart';
import 'package:aibudget/models/models.dart';
import 'package:aibudget/state/data.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

import 'fixtures.dart';

void main() {
  setUpAll(() => initializeDateFormatting('ru'));

  test('Receipt.fromJson парсит ответ бэкенда (Decimal как строки)', () {
    final r = Receipt.fromJson(receiptJson());
    expect(r.status, ReceiptStatus.done);
    expect(r.total, 4370);
    expect(r.store!.title, 'Magnum');
    expect(r.items, hasLength(2));
    expect(r.items.first.quantity, 2);
    expect(r.items.first.product!.kcal, 58);
    expect(r.items[1].isImpulse, isTrue);
    expect(r.items[1].product!.unhealthyReasons, ['sugar']);
  });

  test('статус needs_review', () {
    expect(Receipt.fromJson(receiptJson(status: 'needs_review')).status, ReceiptStatus.needsReview);
  });

  test('Summary.fromJson', () {
    final s = Summary.fromJson(summaryJson());
    expect(s.total, 4370);
    expect(s.byCategory.first.name, 'Продукты');
    expect(s.byCategory.first.share, closeTo(0.77, 0.001));
    expect(s.nutrition.kcal, 4108.4);
  });

  test('Household и роли', () {
    final h = Household.fromJson(householdJson(role: 'child'));
    expect(h.myRole, Role.child);
    expect(h.myRole.canAddReceipts, isFalse);
    expect(Role.admin.canManage, isTrue);
    expect(h.members.single.name, 'Айгерим');
  });

  test('форматирование денег', () {
    expect(money(4370, 'KZT'), '4 370 ₸');
    expect(money(12.5, 'RUB'), '12,50 ₽');
    expect(money(null, 'KZT'), '—');
    expect(qty(0.9), '0.9');
    expect(qty(2), '2');
  });

  test('периоды аналитики', () {
    final now = DateTime(2026, 3, 15, 10);
    expect(Period.month.range(now), (DateTime(2026, 3), DateTime(2026, 3, 16)));
    expect(Period.prevMonth.range(now), (DateTime(2026, 2), DateTime(2026, 3)));
    expect(Period.week.range(now).$1, DateTime(2026, 3, 9));
    final jan = DateTime(2026, 1, 10);
    expect(Period.prevMonth.range(jan).$1, DateTime(2025, 12)); // переход через год
    expect(Period.year.granularity, 'month');
  });
}
