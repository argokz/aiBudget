/// Модели ответов API бэкенда aiBudget (см. backend/app/schemas).
library;

double _num(Object? v) => v == null ? 0 : double.parse(v.toString());
double? _numOrNull(Object? v) => v == null ? null : double.parse(v.toString());
DateTime? _date(Object? v) => v == null ? null : DateTime.parse(v as String).toLocal();

enum Role { owner, admin, member, child }

Role _role(Object? v) => Role.values.byName(v as String);

extension RoleX on Role {
  String get title => switch (this) {
        Role.owner => 'Владелец',
        Role.admin => 'Администратор',
        Role.member => 'Участник',
        Role.child => 'Ребёнок',
      };
  bool get canAddReceipts => this != Role.child;
  bool get canManage => this == Role.owner || this == Role.admin;
}

class User {
  User({required this.id, this.email, this.tgId, required this.name});
  factory User.fromJson(Map<String, dynamic> j) =>
      User(id: j['id'] as int, email: j['email'] as String?, tgId: j['tg_id'] as int?, name: j['name'] as String);

  final int id;
  final String? email;
  final int? tgId;
  final String name;
}

class Member {
  Member({required this.userId, required this.name, required this.role});
  factory Member.fromJson(Map<String, dynamic> j) =>
      Member(userId: j['user_id'] as int, name: j['name'] as String, role: _role(j['role']));

  final int userId;
  final String name;
  final Role role;
}

class Household {
  Household({
    required this.id,
    required this.name,
    required this.currency,
    required this.country,
    required this.myRole,
    required this.members,
  });
  factory Household.fromJson(Map<String, dynamic> j) => Household(
        id: j['id'] as int,
        name: j['name'] as String,
        currency: j['currency'] as String,
        country: j['country'] as String,
        myRole: _role(j['my_role']),
        members: [for (final m in j['members'] as List) Member.fromJson(m as Map<String, dynamic>)],
      );

  final int id;
  final String name;
  final String currency;
  final String country;
  final Role myRole;
  final List<Member> members;
}

class Invite {
  Invite({required this.code, required this.role, required this.expiresAt, this.telegramLink});
  factory Invite.fromJson(Map<String, dynamic> j) => Invite(
        code: j['code'] as String,
        role: _role(j['role']),
        expiresAt: _date(j['expires_at'])!,
        telegramLink: j['telegram_link'] as String?,
      );

  final String code;
  final Role role;
  final DateTime expiresAt;
  final String? telegramLink;
}

class Category {
  Category({required this.id, required this.slug, this.parentId, required this.name, required this.isFood});
  factory Category.fromJson(Map<String, dynamic> j) => Category(
        id: j['id'] as int,
        slug: j['slug'] as String,
        parentId: j['parent_id'] as int?,
        name: j['name_ru'] as String,
        isFood: j['is_food'] as bool,
      );

  final int id;
  final String slug;
  final int? parentId;
  final String name;
  final bool isFood;
}

class Store {
  Store({required this.id, required this.name, this.chain, this.address, this.lat, this.lon});
  factory Store.fromJson(Map<String, dynamic> j) => Store(
        id: j['id'] as int,
        name: j['name'] as String,
        chain: j['chain'] as String?,
        address: j['address'] as String?,
        lat: _numOrNull(j['lat']),
        lon: _numOrNull(j['lon']),
      );

  final int id;
  final String name;
  final String? chain;
  final String? address;
  final double? lat;
  final double? lon;

  String get title => chain ?? name;
}

class Product {
  Product({
    required this.id,
    required this.name,
    required this.isFood,
    this.netWeightG,
    this.kcal,
    this.protein,
    this.fat,
    this.carbs,
    this.healthScore,
    this.unhealthyReasons = const [],
  });
  factory Product.fromJson(Map<String, dynamic> j) => Product(
        id: j['id'] as int,
        name: j['name'] as String,
        isFood: j['is_food'] as bool,
        netWeightG: _numOrNull(j['net_weight_g']),
        kcal: _numOrNull(j['kcal_100g']),
        protein: _numOrNull(j['protein_100g']),
        fat: _numOrNull(j['fat_100g']),
        carbs: _numOrNull(j['carbs_100g']),
        healthScore: j['health_score'] as int?,
        unhealthyReasons: [for (final r in j['unhealthy_reasons'] as List? ?? const []) r as String],
      );

  final int id;
  final String name;
  final bool isFood;
  final double? netWeightG;
  final double? kcal;
  final double? protein;
  final double? fat;
  final double? carbs;
  final int? healthScore;
  final List<String> unhealthyReasons;
}

enum ReceiptStatus {
  processing('processing'),
  done('done'),
  needsReview('needs_review'),
  failed('failed');

  const ReceiptStatus(this.api);
  final String api;

  static ReceiptStatus parse(String v) => values.firstWhere((s) => s.api == v);
}

extension ReceiptStatusX on ReceiptStatus {
  String get title => switch (this) {
        ReceiptStatus.processing => 'Распознаётся…',
        ReceiptStatus.done => 'Готово',
        ReceiptStatus.needsReview => 'Проверьте',
        ReceiptStatus.failed => 'Ошибка',
      };
}

class ReceiptItem {
  ReceiptItem({
    required this.id,
    required this.rawName,
    required this.quantity,
    required this.unit,
    this.unitPrice,
    required this.total,
    this.categoryId,
    required this.isImpulse,
    this.planned,
    this.product,
  });
  factory ReceiptItem.fromJson(Map<String, dynamic> j) => ReceiptItem(
        id: j['id'] as int,
        rawName: j['raw_name'] as String,
        quantity: _num(j['quantity']),
        unit: j['unit'] as String,
        unitPrice: _numOrNull(j['unit_price']),
        total: _num(j['total']),
        categoryId: j['category_id'] as int?,
        isImpulse: j['is_impulse'] as bool,
        planned: j['planned'] as bool?,
        product: j['product'] == null ? null : Product.fromJson(j['product'] as Map<String, dynamic>),
      );

  final int id;
  final String rawName;
  final double quantity;
  final String unit;
  final double? unitPrice;
  final double total;
  final int? categoryId;
  final bool isImpulse;
  final bool? planned; // false — куплено не по списку покупок
  final Product? product;

  String get unitLabel => switch (unit) { 'kg' => 'кг', 'l' => 'л', _ => 'шт' };
}

class Receipt {
  Receipt({
    required this.id,
    required this.status,
    this.purchasedAt,
    this.total,
    required this.currency,
    this.store,
    this.userId,
    this.error,
    this.reviewNote,
    required this.createdAt,
    this.items = const [],
    this.tips = const [],
  });
  factory Receipt.fromJson(Map<String, dynamic> j) => Receipt(
        id: j['id'] as int,
        status: ReceiptStatus.parse(j['status'] as String),
        purchasedAt: _date(j['purchased_at']),
        total: _numOrNull(j['total']),
        currency: j['currency'] as String,
        store: j['store'] == null ? null : Store.fromJson(j['store'] as Map<String, dynamic>),
        userId: j['user_id'] as int?,
        error: j['error'] as String?,
        reviewNote: j['review_note'] as String?,
        createdAt: _date(j['created_at'])!,
        items: [for (final i in j['items'] as List? ?? const []) ReceiptItem.fromJson(i as Map<String, dynamic>)],
        tips: [for (final t in j['tips'] as List? ?? const []) t as String],
      );

  final int id;
  final ReceiptStatus status;
  final DateTime? purchasedAt;
  final double? total;
  final String currency;
  final Store? store;
  final int? userId;
  final String? error;
  final String? reviewNote;
  final DateTime createdAt;
  final List<ReceiptItem> items;
  final List<String> tips; // мягкие советы «чем заменить»

  DateTime get date => purchasedAt ?? createdAt;
}

class Amount {
  Amount({this.key, required this.name, required this.amount, required this.share});
  factory Amount.fromJson(Map<String, dynamic> j) => Amount(
        key: j['key']?.toString(),
        name: j['name'] as String,
        amount: _num(j['amount']),
        share: _num(j['share']),
      );

  final String? key;
  final String name;
  final double amount;
  final double share;
}

class Nutrition {
  Nutrition({
    required this.kcal,
    required this.protein,
    required this.fat,
    required this.carbs,
    required this.sugar,
    required this.unhealthyAmount,
  });
  factory Nutrition.fromJson(Map<String, dynamic> j) => Nutrition(
        kcal: _num(j['kcal']),
        protein: _num(j['protein_g']),
        fat: _num(j['fat_g']),
        carbs: _num(j['carbs_g']),
        sugar: _num(j['sugar_g']),
        unhealthyAmount: _num(j['unhealthy_amount']),
      );

  final double kcal, protein, fat, carbs, sugar, unhealthyAmount;
}

class Summary {
  Summary({
    required this.total,
    required this.receipts,
    required this.avgReceipt,
    required this.impulseTotal,
    this.unplannedTotal = 0,
    required this.byCategory,
    required this.bySubcategory,
    required this.byMember,
    required this.byStore,
    required this.nutrition,
  });
  factory Summary.fromJson(Map<String, dynamic> j) {
    List<Amount> list(String k) => [for (final a in j[k] as List) Amount.fromJson(a as Map<String, dynamic>)];
    return Summary(
      total: _num(j['total']),
      receipts: j['receipts'] as int,
      avgReceipt: _num(j['avg_receipt']),
      impulseTotal: _num(j['impulse_total']),
      unplannedTotal: _num(j['unplanned_total']),
      byCategory: list('by_category'),
      bySubcategory: list('by_subcategory'),
      byMember: list('by_member'),
      byStore: list('by_store'),
      nutrition: Nutrition.fromJson(j['nutrition'] as Map<String, dynamic>),
    );
  }

  final double total;
  final int receipts;
  final double avgReceipt;
  final double impulseTotal;
  final double unplannedTotal;
  final List<Amount> byCategory, bySubcategory, byMember, byStore;
  final Nutrition nutrition;
}

class SeriesPoint {
  SeriesPoint(this.period, this.amount);
  factory SeriesPoint.fromJson(Map<String, dynamic> j) => SeriesPoint(j['period'] as String, _num(j['amount']));

  final String period;
  final double amount;
}

// ---------------- Лимиты, копилки, желания ----------------

enum BudgetLevel { ok, warning, over }

class BudgetStatus {
  BudgetStatus({
    required this.id,
    this.categoryId,
    this.categorySlug,
    required this.categoryName,
    required this.limit,
    required this.spent,
    required this.remaining,
    required this.percent,
    required this.level,
    required this.forecast,
    required this.forecastOver,
    this.dailyAllowance,
  });
  factory BudgetStatus.fromJson(Map<String, dynamic> j) => BudgetStatus(
        id: j['id'] as int,
        categoryId: j['category_id'] as int?,
        categorySlug: j['category_slug'] as String?,
        categoryName: j['category_name'] as String,
        limit: _num(j['limit']),
        spent: _num(j['spent']),
        remaining: _num(j['remaining']),
        percent: _num(j['percent']),
        level: BudgetLevel.values.byName(j['level'] as String),
        forecast: _num(j['forecast']),
        forecastOver: j['forecast_over'] as bool,
        dailyAllowance: _numOrNull(j['daily_allowance']),
      );

  final int id;
  final int? categoryId;
  final String? categorySlug;
  final String categoryName;
  final double limit, spent, remaining, percent, forecast;
  final BudgetLevel level;
  final bool forecastOver;
  final double? dailyAllowance;
}

class Budgets {
  Budgets(this.month, this.items);
  factory Budgets.fromJson(Map<String, dynamic> j) => Budgets(
        j['month'] as String,
        [for (final b in j['budgets'] as List) BudgetStatus.fromJson(b as Map<String, dynamic>)],
      );

  final String month; // 2026-12
  final List<BudgetStatus> items;
}

class Contribution {
  Contribution({required this.id, this.userId, required this.amount, required this.source, this.note, required this.createdAt});
  factory Contribution.fromJson(Map<String, dynamic> j) => Contribution(
        id: j['id'] as int,
        userId: j['user_id'] as int?,
        amount: _num(j['amount']),
        source: j['source'] as String,
        note: j['note'] as String?,
        createdAt: _date(j['created_at'])!,
      );

  final int id;
  final int? userId;
  final double amount;
  final String source; // manual | wishlist | leftover
  final String? note;
  final DateTime createdAt;
}

DateTime? _day(Object? v) => v == null ? null : DateTime.parse(v as String);

class Goal {
  Goal({
    required this.id,
    required this.name,
    required this.emoji,
    required this.target,
    this.deadline,
    required this.saved,
    required this.remaining,
    required this.percent,
    this.monthlyNeeded,
    required this.monthlyPace,
    this.eta,
    this.onTrack,
    this.achieved = false,
    this.recent = const [],
  });
  factory Goal.fromJson(Map<String, dynamic> j) => Goal(
        id: j['id'] as int,
        name: j['name'] as String,
        emoji: j['emoji'] as String,
        target: _num(j['target_amount']),
        deadline: _day(j['deadline']),
        saved: _num(j['saved']),
        remaining: _num(j['remaining']),
        percent: _num(j['percent']),
        monthlyNeeded: _numOrNull(j['monthly_needed']),
        monthlyPace: _num(j['monthly_pace']),
        eta: _day(j['eta']),
        onTrack: j['on_track'] as bool?,
        achieved: j['achieved_at'] != null,
        recent: [for (final c in j['recent'] as List? ?? const []) Contribution.fromJson(c as Map<String, dynamic>)],
      );

  final int id;
  final String name;
  final String emoji;
  final double target;
  final DateTime? deadline;
  final double saved, remaining, percent, monthlyPace;
  final double? monthlyNeeded;
  final DateTime? eta;
  final bool? onTrack;
  final bool achieved;
  final List<Contribution> recent;
}

enum WishDecision { bought, refused }

class Wish {
  Wish({
    required this.id,
    this.userId,
    required this.title,
    required this.price,
    required this.coolOffHours,
    required this.createdAt,
    required this.readyAt,
    this.decision,
    this.goalId,
  });
  factory Wish.fromJson(Map<String, dynamic> j) => Wish(
        id: j['id'] as int,
        userId: j['user_id'] as int?,
        title: j['title'] as String,
        price: _num(j['price']),
        coolOffHours: j['cool_off_hours'] as int,
        createdAt: _date(j['created_at'])!,
        readyAt: _date(j['ready_at'])!,
        decision: j['decision'] == null ? null : WishDecision.values.byName(j['decision'] as String),
        goalId: j['goal_id'] as int?,
      );

  final int id;
  final int? userId;
  final String title;
  final double price;
  final int coolOffHours;
  final DateTime createdAt;
  final DateTime readyAt;
  final WishDecision? decision;
  final int? goalId;

  bool isReady(DateTime now) => !now.isBefore(readyAt);
}

class Wishlist {
  Wishlist(this.items, this.savedByRefusals);
  factory Wishlist.fromJson(Map<String, dynamic> j) => Wishlist(
        [for (final w in j['items'] as List) Wish.fromJson(w as Map<String, dynamic>)],
        _num(j['saved_by_refusals']),
      );

  final List<Wish> items;
  final double savedByRefusals;
}

// ---------------- Список покупок, остаток, отчёт ----------------

class ShoppingItem {
  ShoppingItem({required this.id, required this.title, required this.checked, this.boughtInReceipt, this.priceHint});
  factory ShoppingItem.fromJson(Map<String, dynamic> j) => ShoppingItem(
        id: j['id'] as int,
        title: j['title'] as String,
        checked: j['checked'] as bool,
        boughtInReceipt: j['bought_in_receipt'] as int?,
        priceHint: j['price_hint'] as String?,
      );

  final int id;
  final String title;
  final bool checked;
  final int? boughtInReceipt;
  final String? priceHint; // «дешевле в Small — 590 ₸ (вы платили ~650 ₸)»
}

class Leftover {
  Leftover({required this.month, required this.amount, this.transferred, this.goalId});
  factory Leftover.fromJson(Map<String, dynamic> j) => Leftover(
        month: j['month'] as String,
        amount: _num(j['amount']),
        transferred: _numOrNull(j['transferred']),
        goalId: j['goal_id'] as int?,
      );

  final String month;
  final double amount;
  final double? transferred;
  final int? goalId;

  bool get canTransfer => amount > 0 && transferred == null;
}

class Insight {
  Insight({required this.title, required this.text, this.saving});
  factory Insight.fromJson(Map<String, dynamic> j) =>
      Insight(title: j['title'] as String, text: j['text'] as String, saving: _numOrNull(j['saving']));

  final String title;
  final String text;
  final double? saving;
}

class WeeklyReport {
  WeeklyReport({
    required this.id,
    required this.title,
    required this.ai,
    required this.headline,
    required this.summary,
    required this.insights,
    required this.tip,
  });
  factory WeeklyReport.fromJson(Map<String, dynamic> j) => WeeklyReport(
        id: j['id'] as int,
        title: j['title'] as String,
        ai: j['ai'] as bool,
        headline: j['headline'] as String,
        summary: j['summary'] as String,
        insights: [for (final i in j['insights'] as List) Insight.fromJson(i as Map<String, dynamic>)],
        tip: j['tip'] as String,
      );

  final int id;
  final String title; // «23–29 ноября»
  final bool ai;
  final String headline;
  final String summary;
  final List<Insight> insights;
  final String tip;
}

// ---------------- Здоровье ----------------

enum WeightGoal { lose, maintain, gain }

enum ActivityLevel {
  sedentary('sedentary'),
  light('light'),
  moderate('moderate'),
  active('active'),
  veryActive('very_active');

  const ActivityLevel(this.api);
  final String api;

  static ActivityLevel parse(String v) => values.firstWhere((a) => a.api == v);
}

enum MealType { breakfast, lunch, dinner, snack }

extension MealTypeX on MealType {
  String get title => switch (this) {
        MealType.breakfast => 'Завтрак',
        MealType.lunch => 'Обед',
        MealType.dinner => 'Ужин',
        MealType.snack => 'Перекус',
      };
}

extension ActivityX on ActivityLevel {
  String get title => switch (this) {
        ActivityLevel.sedentary => 'Сидячий образ жизни',
        ActivityLevel.light => '1–3 тренировки в неделю',
        ActivityLevel.moderate => '3–5 тренировок',
        ActivityLevel.active => '6–7 тренировок',
        ActivityLevel.veryActive => 'Физическая работа + спорт',
      };
}

extension WeightGoalX on WeightGoal {
  String get title => switch (this) {
        WeightGoal.lose => 'Похудеть',
        WeightGoal.maintain => 'Держать вес',
        WeightGoal.gain => 'Набрать',
      };
}

class Targets {
  Targets({
    required this.ready,
    this.missing = const [],
    this.bmi,
    this.bmiCategory,
    this.tdee,
    required this.goal,
    this.kcal,
    this.protein,
    this.fat,
    this.carbs,
    this.weeksToTarget,
    this.warnings = const [],
    required this.disclaimer,
  });
  factory Targets.fromJson(Map<String, dynamic> j) => Targets(
        ready: j['ready'] as bool,
        missing: [for (final m in j['missing'] as List) m as String],
        bmi: _numOrNull(j['bmi']),
        bmiCategory: j['bmi_category'] as String?,
        tdee: j['tdee'] as int?,
        goal: WeightGoal.values.byName(j['goal'] as String),
        kcal: j['kcal'] as int?,
        protein: j['protein_g'] as int?,
        fat: j['fat_g'] as int?,
        carbs: j['carbs_g'] as int?,
        weeksToTarget: j['weeks_to_target'] as int?,
        warnings: [for (final w in j['warnings'] as List) w as String],
        disclaimer: j['disclaimer'] as String,
      );

  final bool ready;
  final List<String> missing;
  final double? bmi;
  final String? bmiCategory;
  final int? tdee;
  final WeightGoal goal;
  final int? kcal, protein, fat, carbs, weeksToTarget;
  final List<String> warnings;
  final String disclaimer;
}

class HealthProfile {
  HealthProfile({
    this.sex,
    this.birthYear,
    this.heightCm,
    required this.activity,
    required this.goal,
    this.targetWeightKg,
    required this.paceKgWeek,
    required this.tipsEnabled,
    this.weightKg,
    required this.targets,
  });
  factory HealthProfile.fromJson(Map<String, dynamic> j) => HealthProfile(
        sex: j['sex'] as String?,
        birthYear: j['birth_year'] as int?,
        heightCm: _numOrNull(j['height_cm']),
        activity: ActivityLevel.parse(j['activity'] as String),
        goal: WeightGoal.values.byName(j['goal'] as String),
        targetWeightKg: _numOrNull(j['target_weight_kg']),
        paceKgWeek: _num(j['pace_kg_week']),
        tipsEnabled: j['tips_enabled'] as bool,
        weightKg: _numOrNull(j['weight_kg']),
        targets: Targets.fromJson(j['targets'] as Map<String, dynamic>),
      );

  final String? sex; // male | female
  final int? birthYear;
  final double? heightCm;
  final ActivityLevel activity;
  final WeightGoal goal;
  final double? targetWeightKg;
  final double paceKgWeek;
  final bool tipsEnabled;
  final double? weightKg;
  final Targets targets;
}

class FoodEntry {
  FoodEntry({
    required this.id,
    required this.meal,
    required this.title,
    this.grams,
    required this.kcal,
    required this.protein,
    required this.fat,
    required this.carbs,
  });
  factory FoodEntry.fromJson(Map<String, dynamic> j) => FoodEntry(
        id: j['id'] as int,
        meal: MealType.values.byName(j['meal'] as String),
        title: j['title'] as String,
        grams: _numOrNull(j['grams']),
        kcal: _num(j['kcal']),
        protein: _num(j['protein_g']),
        fat: _num(j['fat_g']),
        carbs: _num(j['carbs_g']),
      );

  final int id;
  final MealType meal;
  final String title;
  final double? grams;
  final double kcal, protein, fat, carbs;
}

class DiaryDay {
  DiaryDay({
    required this.day,
    required this.entries,
    required this.kcal,
    required this.protein,
    required this.fat,
    required this.carbs,
    required this.targets,
  });
  factory DiaryDay.fromJson(Map<String, dynamic> j) => DiaryDay(
        day: _day(j['day'])!,
        entries: [for (final e in j['entries'] as List) FoodEntry.fromJson(e as Map<String, dynamic>)],
        kcal: _num(j['kcal']),
        protein: _num(j['protein_g']),
        fat: _num(j['fat_g']),
        carbs: _num(j['carbs_g']),
        targets: Targets.fromJson(j['targets'] as Map<String, dynamic>),
      );

  final DateTime day;
  final List<FoodEntry> entries;
  final double kcal, protein, fat, carbs;
  final Targets targets;
}

class EstimatedFood {
  EstimatedFood({required this.title, required this.grams, required this.kcal, this.protein = 0, this.fat = 0, this.carbs = 0});
  factory EstimatedFood.fromJson(Map<String, dynamic> j) => EstimatedFood(
        title: j['title'] as String,
        grams: _num(j['grams']),
        kcal: _num(j['kcal']),
        protein: _num(j['protein_g']),
        fat: _num(j['fat_g']),
        carbs: _num(j['carbs_g']),
      );

  final String title;
  final double grams, kcal, protein, fat, carbs;

  Map<String, dynamic> toJson() =>
      {'title': title, 'grams': grams, 'kcal': kcal, 'protein_g': protein, 'fat_g': fat, 'carbs_g': carbs};
}

class FoodEstimate {
  FoodEstimate({required this.isFood, required this.items, required this.confidence, this.note});
  factory FoodEstimate.fromJson(Map<String, dynamic> j) => FoodEstimate(
        isFood: j['is_food'] as bool,
        items: [for (final i in j['items'] as List) EstimatedFood.fromJson(i as Map<String, dynamic>)],
        confidence: j['confidence'] as String,
        note: j['note'] as String?,
      );

  final bool isFood;
  final List<EstimatedFood> items;
  final String confidence;
  final String? note;
}

class PantryItem {
  PantryItem({required this.productId, required this.name, this.kcal100, this.netWeightG, required this.boughtAt});
  factory PantryItem.fromJson(Map<String, dynamic> j) => PantryItem(
        productId: j['product_id'] as int,
        name: j['name'] as String,
        kcal100: _numOrNull(j['kcal_100g']),
        netWeightG: _numOrNull(j['net_weight_g']),
        boughtAt: _date(j['bought_at'])!,
      );

  final int productId;
  final String name;
  final double? kcal100;
  final double? netWeightG;
  final DateTime boughtAt;
}

class Recipe {
  Recipe({
    required this.title,
    required this.minutes,
    required this.servings,
    required this.kcal,
    required this.protein,
    required this.fat,
    required this.carbs,
    required this.uses,
    required this.needToBuy,
    required this.steps,
    required this.healthyNote,
  });
  factory Recipe.fromJson(Map<String, dynamic> j) {
    List<String> strs(String k) => [for (final s in j[k] as List) s as String];
    return Recipe(
      title: j['title'] as String,
      minutes: j['minutes'] as int,
      servings: j['servings'] as int,
      kcal: j['kcal_per_serving'] as int,
      protein: j['protein_g'] as int,
      fat: j['fat_g'] as int,
      carbs: j['carbs_g'] as int,
      uses: strs('uses'),
      needToBuy: strs('need_to_buy'),
      steps: strs('steps'),
      healthyNote: j['healthy_note'] as String,
    );
  }

  final String title;
  final int minutes, servings, kcal, protein, fat, carbs;
  final List<String> uses, needToBuy, steps;
  final String healthyNote;
}

class Recipes {
  Recipes({required this.ready, required this.recipes, required this.pantrySize});
  factory Recipes.fromJson(Map<String, dynamic> j) => Recipes(
        ready: j['day'] != null,
        recipes: [for (final r in j['recipes'] as List) Recipe.fromJson(r as Map<String, dynamic>)],
        pantrySize: j['pantry_size'] as int,
      );

  final bool ready;
  final List<Recipe> recipes;
  final int pantrySize;
}

class WeightPoint {
  WeightPoint(this.day, this.weight);
  factory WeightPoint.fromJson(Map<String, dynamic> j) => WeightPoint(_day(j['day'])!, _num(j['weight_kg']));

  final DateTime day;
  final double weight;
}

// ---------------- Где дешевле ----------------

class StoreOffer {
  StoreOffer({
    required this.storeId,
    required this.storeName,
    this.address,
    required this.price,
    required this.lastSeen,
    required this.mine,
    this.distanceKm,
  });
  factory StoreOffer.fromJson(Map<String, dynamic> j) => StoreOffer(
        storeId: j['store_id'] as int,
        storeName: j['store_name'] as String,
        address: j['address'] as String?,
        price: _num(j['price']),
        lastSeen: _date(j['last_seen'])!,
        mine: j['source'] == 'mine',
        distanceKm: _numOrNull(j['distance_km']),
      );

  final int storeId;
  final String storeName;
  final String? address;
  final double price;
  final DateTime lastSeen;
  final bool mine; // true — сами здесь покупали, false — анонимные данные других семей
  final double? distanceKm;
}

class PricePoint {
  PricePoint(this.at, this.price, this.storeName);
  factory PricePoint.fromJson(Map<String, dynamic> j) =>
      PricePoint(_date(j['observed_at'])!, _num(j['unit_price']), j['store_name'] as String);

  final DateTime at;
  final double price;
  final String storeName;
}

class ProductPrices {
  ProductPrices({required this.product, required this.history, required this.stores, required this.minHouseholds});
  factory ProductPrices.fromJson(Map<String, dynamic> j) => ProductPrices(
        product: Product.fromJson(j['product'] as Map<String, dynamic>),
        history: [for (final p in j['my_history'] as List) PricePoint.fromJson(p as Map<String, dynamic>)],
        stores: [for (final s in j['stores'] as List) StoreOffer.fromJson(s as Map<String, dynamic>)],
        minHouseholds: j['community_min_households'] as int,
      );

  final Product product;
  final List<PricePoint> history;
  final List<StoreOffer> stores;
  final int minHouseholds;
}

class Saving {
  Saving({
    required this.productId,
    required this.productName,
    required this.unit,
    required this.paidAvg,
    required this.best,
    required this.diffPct,
    required this.monthlySaving,
  });
  factory Saving.fromJson(Map<String, dynamic> j) => Saving(
        productId: j['product_id'] as int,
        productName: j['product_name'] as String,
        unit: j['unit'] as String,
        paidAvg: _num(j['paid_avg']),
        best: StoreOffer.fromJson(j['best'] as Map<String, dynamic>),
        diffPct: _num(j['diff_pct']),
        monthlySaving: _num(j['monthly_saving']),
      );

  final int productId;
  final String productName;
  final String unit;
  final double paidAvg;
  final StoreOffer best;
  final double diffPct;
  final double monthlySaving;
}

class Savings {
  Savings(this.totalMonthly, this.items);
  factory Savings.fromJson(Map<String, dynamic> j) => Savings(
        _num(j['total_monthly']),
        [for (final s in j['items'] as List) Saving.fromJson(s as Map<String, dynamic>)],
      );

  final double totalMonthly;
  final List<Saving> items;
}
