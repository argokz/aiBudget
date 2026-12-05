import 'package:aibudget/core/api_client.dart';
import 'package:aibudget/models/models.dart';
import 'package:aibudget/state/auth.dart';

Map<String, dynamic> householdJson({String role = 'owner'}) => {
      'id': 1,
      'name': 'Семья',
      'currency': 'KZT',
      'country': 'KZ',
      'my_role': role,
      'members': [
        {'user_id': 10, 'name': 'Айгерим', 'role': role},
      ],
    };

Map<String, dynamic> receiptJson({String status = 'done', int id = 5}) => {
      'id': id,
      'household_id': 1,
      'user_id': 10,
      'status': status,
      'source': 'vision',
      'purchased_at': '2026-11-30T18:42:00+05:00',
      'total': '4370.00',
      'currency': 'KZT',
      'country': 'KZ',
      'store': {'id': 3, 'name': 'ТОО Magnum', 'chain': 'Magnum', 'address': 'Алматы, Абая 150', 'lat': 43.2, 'lon': 76.9},
      'error': null,
      'review_note': status == 'needs_review' ? 'Сумма не совпадает' : null,
      'created_at': '2026-11-30T13:43:00Z',
      'items': [
        {
          'id': 1, 'position': 0, 'raw_name': 'МОЛОКО 3.2% 1Л', 'quantity': '2.000', 'unit': 'pcs',
          'unit_price': '650.00', 'total': '1300.00', 'category_id': 2, 'is_impulse': false,
          'product': {
            'id': 1, 'name': 'Молоко 3.2% 1 л', 'generic_name': 'молоко', 'brand': null, 'is_food': true,
            'net_weight_g': 1000, 'kcal_100g': 58, 'protein_100g': 3, 'fat_100g': 3.2, 'carbs_100g': 4.7,
            'health_score': 4, 'unhealthy_reasons': <String>[],
          },
        },
        {
          'id': 2, 'position': 1, 'raw_name': 'ШОКОЛАД 85Г', 'quantity': '2.000', 'unit': 'pcs',
          'unit_price': '500.00', 'total': '1000.00', 'category_id': 14, 'is_impulse': true,
          'product': {
            'id': 2, 'name': 'Шоколад 85 г', 'generic_name': 'шоколад', 'brand': null, 'is_food': true,
            'net_weight_g': 85, 'kcal_100g': 540, 'protein_100g': 6, 'fat_100g': 30, 'carbs_100g': 58,
            'health_score': 1, 'unhealthy_reasons': ['sugar'],
          },
        },
      ],
    };

Map<String, dynamic> summaryJson() => {
      'total': '4370.00',
      'receipts': 1,
      'avg_receipt': '4370.00',
      'impulse_total': '1000.00',
      'unplanned_total': '2800.00',
      'by_category': [
        {'key': 'food', 'name': 'Продукты', 'amount': '3370.00', 'share': 0.77},
        {'key': 'gifts', 'name': 'Подарки', 'amount': '1000.00', 'share': 0.23},
      ],
      'by_subcategory': <Map<String, dynamic>>[],
      'by_member': [
        {'key': 10, 'name': 'Айгерим', 'amount': '4370.00', 'share': 1.0},
      ],
      'by_store': [
        {'key': 3, 'name': 'ТОО Magnum', 'amount': '4370.00', 'share': 1.0},
      ],
      'nutrition': {
        'kcal': 4108.4, 'protein_g': 200.1, 'fat_g': 150, 'carbs_g': 300, 'sugar_g': 90, 'unhealthy_amount': '1000.00',
      },
    };

/// Подменённый бэкенд для виджет-тестов.
class FakeApi extends ApiClient {
  FakeApi({this.receiptList = const [], this.validPassword = 'password123'}) : super('http://fake');

  List<Map<String, dynamic>> receiptList;
  final String validPassword;
  final calls = <String>[];

  @override
  Future<String> login(String email, String password) async {
    calls.add('login');
    if (password != validPassword) throw ApiException('Неверный email или пароль', statusCode: 401);
    return 'token';
  }

  @override
  Future<User> me() async => User(id: 10, email: 'a@b.kz', name: 'Айгерим');

  final languages = <String>[];

  @override
  Future<User> updateMe({String? name, String? language}) async {
    if (language != null) languages.add(language);
    return User(id: 10, email: 'a@b.kz', name: name ?? 'Айгерим', language: language ?? 'ru');
  }

  @override
  Future<List<Household>> households() async => [Household.fromJson(householdJson())];

  @override
  Future<List<Receipt>> receipts(int householdId, {int limit = 50, int offset = 0}) async =>
      [for (final r in receiptList) Receipt.fromJson(r)];

  @override
  Future<List<Receipt>> searchReceipts(int householdId, String query) async {
    final normalized = query.replaceFirst(RegExp(r'^[#№]'), '').trim();
    return [for (final r in receiptList) if (r['id'].toString() == normalized) Receipt.fromJson(r)];
  }

  @override
  Future<Receipt> receipt(int householdId, int receiptId) async =>
      Receipt.fromJson(receiptList.firstWhere((r) => r['id'] == receiptId));

  @override
  Future<List<Category>> categories() async => [
        Category(id: 1, slug: 'food', nameRu: 'Продукты', isFood: true),
        Category(id: 2, slug: 'food.dairy', parentId: 1, nameRu: 'Молочные продукты и яйца', isFood: true),
        Category(id: 14, slug: 'food.sweets', parentId: 1, nameRu: 'Сладости и десерты', isFood: true),
      ];

  @override
  Future<Summary> summary(int householdId, DateTime from, DateTime to) async => Summary.fromJson(summaryJson());

  // ---- деньги ----
  final decisions = <(int, WishDecision, int?)>[];
  final contributions = <(int, double)>[];

  @override
  Future<Budgets> budgets(int householdId, {String? month}) async => Budgets.fromJson({
        'month': '2026-12',
        'budgets': [
          budgetJson(1, 'Все расходы', null, limit: '300000', spent: '120000', level: 'ok', percent: 40),
          budgetJson(2, 'Продукты', 1, limit: '80000', spent: '70000', level: 'warning', percent: 87.5, forecastOver: true, slug: 'food'),
          budgetJson(3, 'Кафе, рестораны, доставка', 20, limit: '20000', spent: '26000', level: 'over', percent: 130, slug: 'cafe'),
        ],
      });

  @override
  Future<List<Goal>> goals(int householdId) async => [Goal.fromJson(goalJson())];

  @override
  Future<Goal> contribute(int householdId, int goalId, double amount, {String? note}) async {
    contributions.add((goalId, amount));
    return Goal.fromJson(goalJson());
  }

  @override
  Future<Wishlist> wishlist(int householdId) async => Wishlist.fromJson({
        'items': [
          wishJson(1, 'Наушники', '25000', createdHoursAgo: 2),
          wishJson(2, 'Кроссовки', '40000', createdHoursAgo: 30),
          wishJson(3, 'Кофемашина', '90000', createdHoursAgo: 100, decision: 'refused'),
        ],
        'saved_by_refusals': '90000.00',
      });

  @override
  Future<Wish> decideWish(int householdId, int wishId, WishDecision decision, {int? goalId, bool force = false}) async {
    decisions.add((wishId, decision, goalId));
    return Wish.fromJson(wishJson(wishId, 'x', '1', createdHoursAgo: 30, decision: decision.name));
  }

  // ---- список покупок, остаток, отчёт ----
  final shopping = <ShoppingItem>[
    ShoppingItem(id: 1, title: 'молоко', checked: false, priceHint: 'дешевле в Small — 600 ₸ (вы платили ~667 ₸)'),
    ShoppingItem(id: 2, title: 'хлеб', checked: true, boughtInReceipt: 5),
  ];
  final transfers = <(String, int)>[];
  WeeklyReport? report;
  int reportCalls = 0;

  @override
  Future<List<ShoppingItem>> shoppingList(int householdId) async => List.of(shopping);

  @override
  Future<List<ShoppingItem>> addShopping(int householdId, String text) async {
    for (final t in text.split(',')) {
      shopping.add(ShoppingItem(id: shopping.length + 1, title: t.trim(), checked: false));
    }
    return shopping;
  }

  @override
  Future<List<ShoppingItem>> checkShopping(int householdId, int itemId, bool checked) async {
    final i = shopping.indexWhere((s) => s.id == itemId);
    shopping[i] = ShoppingItem(id: itemId, title: shopping[i].title, checked: checked);
    return shopping;
  }

  @override
  Future<Leftover> leftover(int householdId) async =>
      Leftover(month: '2026-11', amount: 23000, transferred: transfers.isEmpty ? null : 23000);

  @override
  Future<Leftover> transferLeftover(int householdId, String month, int goalId) async {
    transfers.add((month, goalId));
    return Leftover(month: month, amount: 23000, transferred: 23000, goalId: goalId);
  }

  @override
  Future<List<WeeklyReport>> reports(int householdId) async => [?report];

  @override
  Future<WeeklyReport> weeklyReport(int householdId) async {
    reportCalls++;
    return report = WeeklyReport(
      id: 1,
      title: '23–29 ноября',
      ai: true,
      headline: 'Сладкое подорожало вашему бюджету',
      summary: 'Потратили 49 000 ₸.',
      insights: [Insight(title: 'Сладости', text: 'Покупайте реже.', saving: 6000)],
      tip: 'Составляйте список.',
    );
  }

  // ---- здоровье ----
  final food = <FoodEntry>[
    FoodEntry(id: 1, meal: MealType.breakfast, title: 'Овсянка', grams: 250, kcal: 300, protein: 10, fat: 6, carbs: 50),
  ];
  final savedProfiles = <Map<String, dynamic>>[];
  int recipeCalls = 0;

  Targets targets({bool ready = true}) => Targets(
        ready: ready,
        missing: ready ? const [] : const ['рост'],
        bmi: ready ? 26.4 : null,
        bmiCategory: ready ? 'избыточный вес' : null,
        tdee: ready ? 1953 : null,
        goal: WeightGoal.lose,
        kcal: ready ? 1560 : null,
        protein: ready ? 115 : null,
        fat: ready ? 52 : null,
        carbs: ready ? 158 : null,
        weeksToTarget: ready ? 34 : null,
        warnings: ready ? const ['Темп снижен до безопасного: около 0.4 кг в неделю.'] : const [],
        disclaimer: 'Расчёт — ориентир, не медицинская рекомендация.',
      );

  DiaryDay _day() => DiaryDay(
        day: DateTime.now(),
        entries: List.of(food),
        kcal: food.fold(0, (s, e) => s + e.kcal),
        protein: food.fold(0, (s, e) => s + e.protein),
        fat: food.fold(0, (s, e) => s + e.fat),
        carbs: food.fold(0, (s, e) => s + e.carbs),
        targets: targets(),
      );

  @override
  Future<DiaryDay> diary({DateTime? day}) async => _day();

  @override
  Future<FoodEstimate> estimateText(String text) async => FoodEstimate(
        isFood: true,
        items: [
          EstimatedFood(title: 'Плов', grams: 350, kcal: 600, protein: 20, fat: 25, carbs: 70),
          EstimatedFood(title: 'Чай с сахаром', grams: 250, kcal: 40, carbs: 10),
        ],
        confidence: 'medium',
        note: 'Обычная тарелка',
      );

  @override
  Future<DiaryDay> addFood(EstimatedFood item, {MealType? meal, DateTime? day, String source = 'ai'}) async {
    food.add(FoodEntry(id: food.length + 1, meal: MealType.lunch, title: item.title, grams: item.grams,
        kcal: item.kcal, protein: item.protein, fat: item.fat, carbs: item.carbs));
    return _day();
  }

  @override
  Future<HealthProfile> healthProfile() async => HealthProfile(
        sex: 'female', birthYear: 1992, heightCm: 165, activity: ActivityLevel.light, goal: WeightGoal.lose,
        targetWeightKg: 60, paceKgWeek: 0.5, tipsEnabled: true, weightKg: 72, targets: targets());

  @override
  Future<HealthProfile> saveHealthProfile(Map<String, dynamic> body) async {
    savedProfiles.add(body);
    return healthProfile();
  }

  @override
  Future<List<WeightPoint>> weightHistory() async =>
      [WeightPoint(DateTime(2026, 11, 1), 73.2), WeightPoint(DateTime(2026, 11, 15), 72.6), WeightPoint(DateTime(2026, 12, 1), 72)];

  @override
  Future<Recipes> recipes(int householdId) async => recipeCalls == 0
      ? Recipes(ready: false, recipes: const [], pantrySize: 12)
      : await makeRecipes(householdId);

  @override
  Future<Recipes> makeRecipes(int householdId, {bool regenerate = false}) async {
    recipeCalls++;
    return Recipes(ready: true, pantrySize: 12, recipes: [
      Recipe(title: 'Курица с гречкой', minutes: 40, servings: 4, kcal: 450, protein: 35, fat: 12, carbs: 45,
          uses: ['куриное филе', 'гречка'], needToBuy: ['лук'], steps: ['Отварить гречку', 'Потушить курицу'],
          healthyNote: 'Много белка'),
    ]);
  }

  // ---- где дешевле ----
  StoreOffer _offer(String name, double price, {bool mine = true, double? km}) => StoreOffer(
      storeId: name.length, storeName: name, price: price, lastSeen: DateTime(2026, 11, 30), mine: mine, distanceKm: km);

  @override
  Future<Savings> savings(int householdId) async => Savings(200, [
        Saving(productId: 1, productName: 'Молоко 3.2% 1 л', unit: 'pcs', paidAvg: 666.67,
            best: _offer('Small', 600), diffPct: 10, monthlySaving: 200),
      ]);

  @override
  Future<ProductPrices> productPrices(int householdId, int productId, {double? lat, double? lon}) async =>
      ProductPrices(
        product: Product(id: productId, name: 'Молоко 3.2% 1 л', isFood: true, kcal: 58),
        history: [
          PricePoint(DateTime(2026, 11, 1), 700, 'Magnum'),
          PricePoint(DateTime(2026, 11, 20), 600, 'Small'),
        ],
        stores: [_offer('Galmart', 550, mine: false), _offer('Small', 600), _offer('Magnum', 700)],
        minHouseholds: 3,
      );

  @override
  Future<List<SeriesPoint>> timeseries(int householdId, DateTime from, DateTime to, String granularity) async =>
      [SeriesPoint('2026-11-29', 1000), SeriesPoint('2026-11-30', 3370)];
}

class MemoryTokenStorage implements TokenStorage {
  MemoryTokenStorage([this.token]);
  String? token;

  @override
  Future<String?> read() async => token;
  @override
  Future<void> write(String token) async => this.token = token;
  @override
  Future<void> clear() async => token = null;
}

Map<String, dynamic> budgetJson(int id, String name, int? categoryId,
        {required String limit, required String spent, required String level, required double percent,
        bool forecastOver = false, String? slug}) =>
    {
      'id': id,
      'category_id': categoryId,
      'category_slug': slug,
      'category_name': name,
      'limit': limit,
      'spent': spent,
      'remaining': (double.parse(limit) - double.parse(spent)).toStringAsFixed(2),
      'percent': percent,
      'level': level,
      'forecast': forecastOver ? '95000.00' : spent,
      'forecast_over': forecastOver,
      'daily_allowance': level == 'over' ? '0.00' : '450.00',
    };

Map<String, dynamic> goalJson() => {
      'id': 7,
      'name': 'Отпуск',
      'emoji': '🏖',
      'target_amount': '500000.00',
      'deadline': '2027-06-01',
      'archived': false,
      'achieved_at': null,
      'created_at': '2026-11-01T00:00:00Z',
      'saved': '100000.00',
      'remaining': '400000.00',
      'percent': 20.0,
      'monthly_needed': '66667',
      'monthly_pace': '100000.00',
      'eta': '2027-03-01',
      'on_track': true,
      'recent': [
        {'id': 1, 'user_id': 10, 'amount': '100000.00', 'source': 'manual', 'note': null, 'created_at': '2026-11-02T00:00:00Z'},
      ],
    };

Map<String, dynamic> wishJson(int id, String title, String price, {required int createdHoursAgo, String? decision}) {
  final created = DateTime.now().toUtc().subtract(Duration(hours: createdHoursAgo));
  return {
    'id': id,
    'user_id': 10,
    'title': title,
    'price': price,
    'category_id': null,
    'cool_off_hours': 24,
    'created_at': created.toIso8601String(),
    'ready_at': created.add(const Duration(hours: 24)).toIso8601String(),
    'decision': decision,
    'decided_at': null,
    'goal_id': null,
  };
}
