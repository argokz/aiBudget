import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../models/models.dart';
import 'auth.dart';

// ---------------- Семьи (хозяйства) ----------------

final householdsProvider = FutureProvider<List<Household>>((ref) async {
  final user = await ref.watch(authProvider.future);
  if (user == null) return const [];
  return ref.read(apiProvider).households();
});

class SelectedHousehold extends Notifier<int?> {
  @override
  int? build() => null;

  void select(int id) => state = id;
}

final selectedHouseholdProvider = NotifierProvider<SelectedHousehold, int?>(SelectedHousehold.new);

final currentHouseholdProvider = FutureProvider<Household>((ref) async {
  final households = await ref.watch(householdsProvider.future);
  if (households.isEmpty) throw StateError('Нет ни одного хозяйства');
  final id = ref.watch(selectedHouseholdProvider);
  return households.firstWhere((h) => h.id == id, orElse: () => households.first);
});

// ---------------- Чеки ----------------

final receiptsProvider = FutureProvider<List<Receipt>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).receipts(household.id, limit: 100);
});

final receiptProvider = FutureProvider.autoDispose.family<Receipt, int>((ref, id) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).receipt(household.id, id);
});

final categoriesProvider = FutureProvider<List<Category>>((ref) => ref.read(apiProvider).categories());

/// После любого изменения чеков обновляем ленту и аналитику.
void invalidateReceiptData(WidgetRef ref) {
  ref.invalidate(receiptsProvider);
  ref.invalidate(budgetsProvider);
  ref.invalidate(shoppingListProvider);
  ref.invalidate(summaryProvider);
  ref.invalidate(timeseriesProvider);
}

// ---------------- Аналитика ----------------

enum Period { week, month, prevMonth, threeMonths, year }

extension PeriodX on Period {
  String get title => switch (this) {
        Period.week => '7 дней',
        Period.month => 'Этот месяц',
        Period.prevMonth => 'Прошлый месяц',
        Period.threeMonths => '3 месяца',
        Period.year => 'Год',
      };

  (DateTime, DateTime) range(DateTime now) {
    final today = DateTime(now.year, now.month, now.day);
    final tomorrow = today.add(const Duration(days: 1));
    return switch (this) {
      Period.week => (today.subtract(const Duration(days: 6)), tomorrow),
      Period.month => (DateTime(now.year, now.month), tomorrow),
      Period.prevMonth => (DateTime(now.year, now.month - 1), DateTime(now.year, now.month)),
      Period.threeMonths => (DateTime(now.year, now.month - 2), tomorrow),
      Period.year => (DateTime(now.year - 1, now.month, now.day + 1), tomorrow),
    };
  }

  String get granularity => switch (this) {
        Period.week || Period.month || Period.prevMonth => 'day',
        Period.threeMonths => 'week',
        Period.year => 'month',
      };
}

class SelectedPeriod extends Notifier<Period> {
  @override
  Period build() => Period.month;

  void select(Period p) => state = p;
}

final periodProvider = NotifierProvider<SelectedPeriod, Period>(SelectedPeriod.new);

final summaryProvider = FutureProvider<Summary>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  final (from, to) = ref.watch(periodProvider).range(DateTime.now());
  return ref.read(apiProvider).summary(household.id, from, to);
});

final timeseriesProvider = FutureProvider<List<SeriesPoint>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  final period = ref.watch(periodProvider);
  final (from, to) = period.range(DateTime.now());
  return ref.read(apiProvider).timeseries(household.id, from, to, period.granularity);
});

// ---------------- Лимиты, копилки, желания ----------------

final budgetsProvider = FutureProvider<Budgets>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).budgets(household.id);
});

final goalsProvider = FutureProvider<List<Goal>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).goals(household.id);
});

final wishlistProvider = FutureProvider<Wishlist>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).wishlist(household.id);
});

final shoppingListProvider = FutureProvider<List<ShoppingItem>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).shoppingList(household.id);
});

final leftoverProvider = FutureProvider<Leftover>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).leftover(household.id);
});

final reportsProvider = FutureProvider<List<WeeklyReport>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).reports(household.id);
});

// ---------------- Здоровье (личное) ----------------

final healthProfileProvider = FutureProvider<HealthProfile>((ref) async {
  await ref.watch(authProvider.future);
  return ref.read(apiProvider).healthProfile();
});

final weightHistoryProvider = FutureProvider<List<WeightPoint>>((ref) async {
  await ref.watch(authProvider.future);
  return ref.read(apiProvider).weightHistory();
});

class SelectedDay extends Notifier<DateTime?> {
  @override
  DateTime? build() => null; // null — сегодня (по времени сервера/семьи)

  void set(DateTime? day) => state = day;
}

final diaryDayProvider = NotifierProvider<SelectedDay, DateTime?>(SelectedDay.new);

final diaryProvider = FutureProvider<DiaryDay>((ref) async {
  await ref.watch(authProvider.future);
  return ref.read(apiProvider).diary(day: ref.watch(diaryDayProvider));
});

final pantryProvider = FutureProvider<List<PantryItem>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).pantry(household.id);
});

final recipesProvider = FutureProvider<Recipes>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).recipes(household.id);
});

// ---------------- Где дешевле ----------------

final savingsProvider = FutureProvider<Savings>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).savings(household.id);
});

/// Цены товара по магазинам; (productId, lat, lon) — координаты нужны, чтобы показать расстояние.
final productPricesProvider =
    FutureProvider.autoDispose.family<ProductPrices, (int, double?, double?)>((ref, args) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).productPrices(household.id, args.$1, lat: args.$2, lon: args.$3);
});
