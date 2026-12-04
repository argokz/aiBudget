import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../models/models.dart';
import 'auth.dart';
import 'lang.dart';
import '../l10n/l10n.dart';

/// Поток «сохранённое → свежее» (см. ApiClient.swr). path/query совпадают с запросом метода fetch.
Stream<T> _swr<T>(
  Ref ref,
  String path,
  Future<T> Function(ApiClient api) fetch,
  T Function(dynamic json) parse, {
  Map<String, dynamic>? query,
}) {
  final api = ref.read(apiProvider);
  return api.swr(path, () => fetch(api), parse, query: query);
}

List<T> _list<T>(dynamic json, T Function(Map<String, dynamic>) f) => [
  for (final x in json as List) f(x as Map<String, dynamic>),
];

Map<String, dynamic> _map(dynamic json) => json as Map<String, dynamic>;

// ---------------- Семьи (хозяйства) ----------------

final householdsProvider = StreamProvider<List<Household>>((ref) async* {
  final user = await ref.watch(authProvider.future);
  if (user == null) {
    yield const [];
    return;
  }
  yield* _swr(ref, '/households', (api) => api.households(), (j) => _list(j, Household.fromJson));
});

class SelectedHousehold extends Notifier<int?> {
  @override
  int? build() => null;

  void select(int id) => state = id;
}

final selectedHouseholdProvider = NotifierProvider<SelectedHousehold, int?>(SelectedHousehold.new);

final currentHouseholdProvider = FutureProvider<Household>((ref) async {
  final households = await ref.watch(householdsProvider.future);
  if (households.isEmpty) throw StateError(tr('Нет ни одного хозяйства'));
  final id = ref.watch(selectedHouseholdProvider);
  return households.firstWhere((h) => h.id == id, orElse: () => households.first);
});

// ---------------- Чеки ----------------

final receiptsProvider = StreamProvider<List<Receipt>>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(
    ref,
    '/households/${h.id}/receipts',
    (api) => api.receipts(h.id, limit: 100),
    (j) => _list(j, Receipt.fromJson),
    query: {'limit': 100, 'offset': 0},
  );
});

final receiptProvider = StreamProvider.autoDispose.family<Receipt, int>((ref, id) async* {
  ref.watch(langProvider); // тексты (советы, отчёт, рецепты) — на языке интерфейса
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(
    ref,
    '/households/${h.id}/receipts/$id',
    (api) => api.receipt(h.id, id),
    (j) => Receipt.fromJson(_map(j)),
  );
});

final categoriesProvider = FutureProvider<List<Category>>((ref) => ref.read(apiProvider).categories());

/// После любого изменения чеков обновляем ленту и аналитику.
void invalidateReceiptData(WidgetRef ref) {
  ref.invalidate(receiptsProvider);
  ref.invalidate(budgetsProvider);
  ref.invalidate(shoppingListProvider);
  ref.invalidate(summaryProvider);
  ref.invalidate(monthSummaryProvider);
  ref.invalidate(timeseriesProvider);
}

// ---------------- Аналитика ----------------

enum Period { week, month, prevMonth, threeMonths, year }

extension PeriodX on Period {
  String get title => switch (this) {
    Period.week => tr('7 дней'),
    Period.month => tr('Этот месяц'),
    Period.prevMonth => tr('Прошлый месяц'),
    Period.threeMonths => tr('3 месяца'),
    Period.year => tr('Год'),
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

final summaryProvider = StreamProvider<Summary>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  final (from, to) = ref.watch(periodProvider).range(DateTime.now());
  yield* _swr(
    ref,
    '/households/${h.id}/analytics/summary',
    (api) => api.summary(h.id, from, to),
    (j) => Summary.fromJson(_map(j)),
    query: {'date_from': from.toUtc().toIso8601String(), 'date_to': to.toUtc().toIso8601String()},
  );
});

/// Сводка за текущий месяц для главного экрана (не зависит от периода, выбранного в аналитике).
final monthSummaryProvider = StreamProvider<Summary>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  final (from, to) = Period.month.range(DateTime.now());
  yield* _swr(
    ref,
    '/households/${h.id}/analytics/summary',
    (api) => api.summary(h.id, from, to),
    (j) => Summary.fromJson(_map(j)),
    query: {'date_from': from.toUtc().toIso8601String(), 'date_to': to.toUtc().toIso8601String()},
  );
});

final timeseriesProvider = StreamProvider<List<SeriesPoint>>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  final period = ref.watch(periodProvider);
  final (from, to) = period.range(DateTime.now());
  yield* _swr(
    ref,
    '/households/${h.id}/analytics/timeseries',
    (api) => api.timeseries(h.id, from, to, period.granularity),
    (j) => _list(j, SeriesPoint.fromJson),
    query: {
      'date_from': from.toUtc().toIso8601String(),
      'date_to': to.toUtc().toIso8601String(),
      'granularity': period.granularity,
    },
  );
});

// ---------------- Лимиты, копилки, желания ----------------

final budgetsProvider = StreamProvider<Budgets>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(ref, '/households/${h.id}/budgets', (api) => api.budgets(h.id), (j) => Budgets.fromJson(_map(j)));
});

final goalsProvider = StreamProvider<List<Goal>>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(ref, '/households/${h.id}/goals', (api) => api.goals(h.id), (j) => _list(j, Goal.fromJson));
});

final wishlistProvider = StreamProvider<Wishlist>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(ref, '/households/${h.id}/wishlist', (api) => api.wishlist(h.id), (j) => Wishlist.fromJson(_map(j)));
});

final shoppingListProvider = StreamProvider<List<ShoppingItem>>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(
    ref,
    '/households/${h.id}/shopping-list',
    (api) => api.shoppingList(h.id),
    (j) => _list(j, ShoppingItem.fromJson),
  );
});

final leftoverProvider = StreamProvider<Leftover>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(
    ref,
    '/households/${h.id}/budgets/leftover',
    (api) => api.leftover(h.id),
    (j) => Leftover.fromJson(_map(j)),
  );
});

final reportsProvider = StreamProvider<List<WeeklyReport>>((ref) async* {
  ref.watch(langProvider); // тексты (советы, отчёт, рецепты) — на языке интерфейса
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(
    ref,
    '/households/${h.id}/reports',
    (api) => api.reports(h.id),
    (j) => _list(j, WeeklyReport.fromJson),
    query: {'limit': 4},
  );
});

// ---------------- Здоровье (личное) ----------------

final healthProfileProvider = StreamProvider<HealthProfile>((ref) async* {
  await ref.watch(authProvider.future);
  yield* _swr(ref, '/me/health/profile', (api) => api.healthProfile(), (j) => HealthProfile.fromJson(_map(j)));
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

final todayDiaryProvider = StreamProvider<DiaryDay>((ref) => _diary(ref, null));

final diaryProvider = StreamProvider<DiaryDay>((ref) {
  final day = ref.watch(diaryDayProvider);
  return _diary(ref, day);
});

Stream<DiaryDay> _diary(Ref ref, DateTime? day) async* {
  await ref.watch(authProvider.future);
  yield* _swr(
    ref,
    '/me/health/diary',
    (api) => api.diary(day: day),
    (j) => DiaryDay.fromJson(_map(j)),
    query: {if (day != null) 'day': day.toIso8601String().substring(0, 10)},
  );
}

final pantryProvider = FutureProvider<List<PantryItem>>((ref) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).pantry(household.id);
});

final recipesProvider = FutureProvider<Recipes>((ref) async {
  ref.watch(langProvider); // тексты (советы, отчёт, рецепты) — на языке интерфейса
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).recipes(household.id);
});

// ---------------- Где дешевле ----------------

final savingsProvider = StreamProvider<Savings>((ref) async* {
  final h = await ref.watch(currentHouseholdProvider.future);
  yield* _swr(ref, '/households/${h.id}/prices/savings', (api) => api.savings(h.id), (j) => Savings.fromJson(_map(j)));
});

/// Цены товара по магазинам; (productId, lat, lon) — координаты нужны, чтобы показать расстояние.
final productPricesProvider = FutureProvider.autoDispose.family<ProductPrices, (int, double?, double?)>((
  ref,
  args,
) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  return ref.read(apiProvider).productPrices(household.id, args.$1, lat: args.$2, lon: args.$3);
});

/// Категории по slug — чтобы показывать названия на языке интерфейса (сервер присылает русские).
final categoriesBySlugProvider = Provider<Map<String, Category>>((ref) {
  final list = ref.watch(categoriesProvider).value ?? const <Category>[];
  return {for (final c in list) c.slug: c};
});

String categoryLabel(Map<String, Category> bySlug, String? slug, String fallback) {
  if (slug == null) return tr('Без категории');
  return bySlug[slug]?.name ?? fallback;
}

String budgetLabel(Map<String, Category> bySlug, BudgetStatus s) =>
    s.categorySlug == null ? tr('Все расходы') : bySlug[s.categorySlug]?.name ?? s.categoryName;
