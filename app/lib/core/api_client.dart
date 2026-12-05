import 'package:dio/dio.dart';

import '../models/models.dart';
import 'cache.dart';
import '../l10n/l10n.dart';

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

/// HTTP-клиент бэкенда. Токен хранится в памяти; сохранением занимается AuthNotifier.
class ApiClient {
  ApiClient(String baseUrl, {Dio? dio, this.onUnauthorized, this.cache})
    : dio =
          dio ??
          Dio(
            BaseOptions(
              baseUrl: baseUrl,
              connectTimeout: const Duration(seconds: 10),
              receiveTimeout: const Duration(seconds: 60),
            ),
          ) {
    this.dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) {
          if (token != null) options.headers['Authorization'] = 'Bearer $token';
          // Сервер отвечает на языке интерфейса: ошибки, отчёт недели, рецепты, советы.
          options.headers['Accept-Language'] = localeCode;
          handler.next(options);
        },
        onResponse: (response, handler) {
          onConnectivity?.call(true);
          final req = response.requestOptions;
          if (req.method == 'GET' && response.statusCode == 200) {
            cache?.write(
              cacheKey(req.path, req.queryParameters, lang: req.headers['Accept-Language'] as String?),
              response.data,
            );
          }
          handler.next(response);
        },
        onError: (e, handler) {
          if (e.response?.statusCode == 401 && token != null) onUnauthorized?.call();
          if (e.response == null && e.type != DioExceptionType.cancel) onConnectivity?.call(false);
          handler.next(e);
        },
      ),
    );
  }

  final Dio dio;
  final ResponseCache? cache;
  String? token;
  void Function()? onUnauthorized;
  void Function(bool online)? onConnectivity;

  /// «Сначала сохранённое, потом свежее»: отдаёт кэш (если сеть в этой сессии ещё не отвечала по этому
  /// адресу), затем данные из сети. Без сети — последние сохранённые данные вместо ошибки.
  Stream<T> swr<T>(
    String path,
    Future<T> Function() fetch,
    T Function(dynamic json) parse, {
    Map<String, dynamic>? query,
  }) async* {
    final key = cacheKey(path, query);
    final c = cache;
    var shown = false;
    if (c != null && !c.isFresh(key)) {
      final cached = c.read(key);
      if (cached != null) {
        try {
          yield parse(cached);
          shown = true;
        } catch (_) {
          /* старый формат кэша — просто ждём сеть */
        }
      }
    }
    try {
      yield await fetch();
    } on ApiException catch (e) {
      if (e.statusCode != null) rethrow; // ответ сервера (403, 404…) — это не «нет сети»
      if (shown) return;
      final cached = c?.read(key);
      if (cached == null) rethrow;
      yield parse(cached);
    }
  }

  Future<T> _call<T>(Future<Response<dynamic>> Function() request, T Function(dynamic data) parse) async {
    try {
      final response = await request();
      return parse(response.data);
    } on DioException catch (e) {
      throw ApiException(_message(e), statusCode: e.response?.statusCode);
    }
  }

  /// Ответы с текстами зависят от языка — кэшируем их отдельно для каждого.
  static String cacheKey(String path, Map<String, dynamic>? query, {String? lang}) =>
      '${ResponseCache.key(path, query)}#${lang ?? localeCode}';

  static String _message(DioException e) {
    final data = e.response?.data;
    if (data is Map && data['detail'] != null) {
      final detail = data['detail'];
      if (detail is String) return detail;
      if (detail is List && detail.isNotEmpty) {
        final first = detail.first;
        if (first is Map && first['msg'] != null) return tr('Проверьте данные: {0}', [first['msg']]);
      }
    }
    return switch (e.type) {
      DioExceptionType.connectionTimeout || DioExceptionType.connectionError => tr('Нет связи с сервером'),
      DioExceptionType.receiveTimeout => tr('Сервер долго не отвечает'),
      _ => tr('Ошибка сервера ({0})', [e.response?.statusCode ?? '—']),
    };
  }

  // ---- auth ----
  Future<String> login(String email, String password) => _call(
    () => dio.post('/auth/login', data: {'email': email, 'password': password}),
    (d) => d['access_token'] as String,
  );

  Future<String> register(String email, String password, String name) => _call(
    () =>
        dio.post('/auth/register', data: {'email': email, 'password': password, 'name': name, 'language': localeCode}),
    (d) => d['access_token'] as String,
  );

  Future<User> me() => _call(() => dio.get('/auth/me'), (d) => User.fromJson(d as Map<String, dynamic>));

  Future<User> updateMe({String? name, String? language}) => _call(
    () => dio.patch('/auth/me', data: {'name': ?name, 'language': ?language}),
    (d) => User.fromJson(d as Map<String, dynamic>),
  );

  // ---- households ----
  Future<List<Household>> households() => _call(
    () => dio.get('/households'),
    (d) => [for (final h in d as List) Household.fromJson(h as Map<String, dynamic>)],
  );

  Future<Household> createHousehold(String name, {String currency = 'KZT', String country = 'KZ'}) => _call(
    () => dio.post('/households', data: {'name': name, 'currency': currency, 'country': country}),
    (d) => Household.fromJson(d as Map<String, dynamic>),
  );

  Future<Household> joinHousehold(String code) => _call(
    () => dio.post('/households/join/${Uri.encodeComponent(code.trim())}'),
    (d) => Household.fromJson(d as Map<String, dynamic>),
  );

  Future<Invite> createInvite(int householdId, Role role) => _call(
    () => dio.post('/households/$householdId/invites', data: {'role': role.name}),
    (d) => Invite.fromJson(d as Map<String, dynamic>),
  );

  Future<void> changeRole(int householdId, int userId, Role role) =>
      _call(() => dio.patch('/households/$householdId/members/$userId', data: {'role': role.name}), (_) {});

  Future<void> removeMember(int householdId, int userId) =>
      _call(() => dio.delete('/households/$householdId/members/$userId'), (_) {});

  // ---- receipts ----
  Future<Receipt> uploadReceipt(int householdId, List<int> bytes, String filename, {double? lat, double? lon}) => _call(
    () => dio.post(
      '/households/$householdId/receipts',
      data: FormData.fromMap({
        'file': MultipartFile.fromBytes(bytes, filename: filename),
        'lat': ?lat?.toString(),
        'lon': ?lon?.toString(),
      }),
    ),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  Future<Receipt> submitQr(int householdId, String qrText, {double? lat, double? lon}) => _call(
    () => dio.post('/households/$householdId/receipts/qr', data: {'qr_text': qrText, 'lat': lat, 'lon': lon}),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  Future<List<Receipt>> receipts(int householdId, {int limit = 50, int offset = 0}) => _call(
    () => dio.get('/households/$householdId/receipts', queryParameters: {'limit': limit, 'offset': offset}),
    (d) => [for (final r in d as List) Receipt.fromJson(r as Map<String, dynamic>)],
  );

  Future<List<Receipt>> searchReceipts(int householdId, String query) => _call(
    () => dio.get('/households/$householdId/receipts', queryParameters: {'limit': 100, 'search': query}),
    (d) => [for (final r in d as List) Receipt.fromJson(r as Map<String, dynamic>)],
  );

  Future<Receipt> receipt(int householdId, int receiptId) => _call(
    () => dio.get('/households/$householdId/receipts/$receiptId'),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  Future<void> deleteReceipt(int householdId, int receiptId) =>
      _call(() => dio.delete('/households/$householdId/receipts/$receiptId'), (_) {});

  Future<Receipt> reprocessReceipt(int householdId, int receiptId) => _call(
    () => dio.post('/households/$householdId/receipts/$receiptId/reprocess'),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  Future<Receipt> updateItem(int householdId, int receiptId, int itemId, Map<String, dynamic> changes) => _call(
    () => dio.patch('/households/$householdId/receipts/$receiptId/items/$itemId', data: changes),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  Future<Receipt> deleteItem(int householdId, int receiptId, int itemId) => _call(
    () => dio.delete('/households/$householdId/receipts/$receiptId/items/$itemId'),
    (d) => Receipt.fromJson(d as Map<String, dynamic>),
  );

  // ---- справочники и аналитика ----
  Future<List<Category>> categories() => _call(
    () => dio.get('/categories'),
    (d) => [for (final c in d as List) Category.fromJson(c as Map<String, dynamic>)],
  );

  Future<Summary> summary(int householdId, DateTime from, DateTime to) => _call(
    () => dio.get(
      '/households/$householdId/analytics/summary',
      queryParameters: {'date_from': from.toUtc().toIso8601String(), 'date_to': to.toUtc().toIso8601String()},
    ),
    (d) => Summary.fromJson(d as Map<String, dynamic>),
  );

  Future<List<SeriesPoint>> timeseries(int householdId, DateTime from, DateTime to, String granularity) => _call(
    () => dio.get(
      '/households/$householdId/analytics/timeseries',
      queryParameters: {
        'date_from': from.toUtc().toIso8601String(),
        'date_to': to.toUtc().toIso8601String(),
        'granularity': granularity,
      },
    ),
    (d) => [for (final p in d as List) SeriesPoint.fromJson(p as Map<String, dynamic>)],
  );

  // ---- лимиты ----
  Future<Budgets> budgets(int householdId, {String? month}) => _call(
    () => dio.get('/households/$householdId/budgets', queryParameters: {'month': ?month}),
    (d) => Budgets.fromJson(d as Map<String, dynamic>),
  );

  Future<Budgets> createBudget(int householdId, int? categoryId, double limit) => _call(
    () => dio.post('/households/$householdId/budgets', data: {'category_id': categoryId, 'monthly_limit': limit}),
    (d) => Budgets.fromJson(d as Map<String, dynamic>),
  );

  Future<Budgets> updateBudget(int householdId, int budgetId, double limit) => _call(
    () => dio.patch('/households/$householdId/budgets/$budgetId', data: {'monthly_limit': limit}),
    (d) => Budgets.fromJson(d as Map<String, dynamic>),
  );

  Future<void> deleteBudget(int householdId, int budgetId) =>
      _call(() => dio.delete('/households/$householdId/budgets/$budgetId'), (_) {});

  // ---- копилки ----
  Future<List<Goal>> goals(int householdId) => _call(
    () => dio.get('/households/$householdId/goals'),
    (d) => [for (final g in d as List) Goal.fromJson(g as Map<String, dynamic>)],
  );

  Future<Goal> createGoal(
    int householdId, {
    required String name,
    required String emoji,
    required double target,
    DateTime? deadline,
  }) => _call(
    () => dio.post(
      '/households/$householdId/goals',
      data: {
        'name': name,
        'emoji': emoji,
        'target_amount': target,
        'deadline': ?deadline?.toIso8601String().substring(0, 10),
      },
    ),
    (d) => Goal.fromJson(d as Map<String, dynamic>),
  );

  Future<Goal> updateGoal(int householdId, int goalId, Map<String, dynamic> changes) => _call(
    () => dio.patch('/households/$householdId/goals/$goalId', data: changes),
    (d) => Goal.fromJson(d as Map<String, dynamic>),
  );

  Future<void> deleteGoal(int householdId, int goalId) =>
      _call(() => dio.delete('/households/$householdId/goals/$goalId'), (_) {});

  Future<Goal> contribute(int householdId, int goalId, double amount, {String? note}) => _call(
    () => dio.post('/households/$householdId/goals/$goalId/contributions', data: {'amount': amount, 'note': ?note}),
    (d) => Goal.fromJson(d as Map<String, dynamic>),
  );

  // ---- список желаний ----
  Future<Wishlist> wishlist(int householdId) =>
      _call(() => dio.get('/households/$householdId/wishlist'), (d) => Wishlist.fromJson(d as Map<String, dynamic>));

  Future<Wish> addWish(int householdId, String title, double price, int coolOffHours) => _call(
    () => dio.post(
      '/households/$householdId/wishlist',
      data: {'title': title, 'price': price, 'cool_off_hours': coolOffHours},
    ),
    (d) => Wish.fromJson(d as Map<String, dynamic>),
  );

  Future<Wish> decideWish(int householdId, int wishId, WishDecision decision, {int? goalId, bool force = false}) =>
      _call(
        () => dio.post(
          '/households/$householdId/wishlist/$wishId/decision',
          data: {'decision': decision.name, 'goal_id': goalId, 'force': force},
        ),
        (d) => Wish.fromJson(d as Map<String, dynamic>),
      );

  Future<void> deleteWish(int householdId, int wishId) =>
      _call(() => dio.delete('/households/$householdId/wishlist/$wishId'), (_) {});

  // ---- список покупок ----
  Future<List<ShoppingItem>> shoppingList(int householdId) => _call(
    () => dio.get('/households/$householdId/shopping-list'),
    (d) => [for (final i in d as List) ShoppingItem.fromJson(i as Map<String, dynamic>)],
  );

  Future<List<ShoppingItem>> addShopping(int householdId, String text) => _call(
    () => dio.post(
      '/households/$householdId/shopping-list',
      data: {
        'titles': [text],
      },
    ),
    (d) => [for (final i in d as List) ShoppingItem.fromJson(i as Map<String, dynamic>)],
  );

  Future<List<ShoppingItem>> checkShopping(int householdId, int itemId, bool checked) => _call(
    () => dio.patch('/households/$householdId/shopping-list/$itemId', data: {'checked': checked}),
    (d) => [for (final i in d as List) ShoppingItem.fromJson(i as Map<String, dynamic>)],
  );

  Future<void> deleteShopping(int householdId, int itemId) =>
      _call(() => dio.delete('/households/$householdId/shopping-list/$itemId'), (_) {});

  Future<void> clearCheckedShopping(int householdId) =>
      _call(() => dio.post('/households/$householdId/shopping-list/clear-checked'), (_) {});

  // ---- остаток лимита ----
  Future<Leftover> leftover(int householdId) => _call(
    () => dio.get('/households/$householdId/budgets/leftover'),
    (d) => Leftover.fromJson(d as Map<String, dynamic>),
  );

  Future<Leftover> transferLeftover(int householdId, String month, int goalId) => _call(
    () => dio.post('/households/$householdId/budgets/leftover', data: {'month': month, 'goal_id': goalId}),
    (d) => Leftover.fromJson(d as Map<String, dynamic>),
  );

  // ---- отчёты ----
  Future<List<WeeklyReport>> reports(int householdId) => _call(
    () => dio.get('/households/$householdId/reports', queryParameters: {'limit': 4}),
    (d) => [for (final r in d as List) WeeklyReport.fromJson(r as Map<String, dynamic>)],
  );

  Future<WeeklyReport> weeklyReport(int householdId) => _call(
    () => dio.post(
      '/households/$householdId/reports/weekly',
      options: Options(receiveTimeout: const Duration(minutes: 3)),
    ),
    (d) => WeeklyReport.fromJson(d as Map<String, dynamic>),
  );

  // ---- здоровье ----
  String _date(DateTime d) => d.toIso8601String().substring(0, 10);

  Future<HealthProfile> healthProfile() =>
      _call(() => dio.get('/me/health/profile'), (d) => HealthProfile.fromJson(d as Map<String, dynamic>));

  Future<HealthProfile> saveHealthProfile(Map<String, dynamic> body) =>
      _call(() => dio.put('/me/health/profile', data: body), (d) => HealthProfile.fromJson(d as Map<String, dynamic>));

  Future<List<WeightPoint>> weightHistory() => _call(
    () => dio.get('/me/health/weight'),
    (d) => [for (final w in d as List) WeightPoint.fromJson(w as Map<String, dynamic>)],
  );

  Future<List<WeightPoint>> addWeight(double kg) => _call(
    () => dio.post('/me/health/weight', data: {'weight_kg': kg}),
    (d) => [for (final w in d as List) WeightPoint.fromJson(w as Map<String, dynamic>)],
  );

  Future<DiaryDay> diary({DateTime? day}) => _call(
    () => dio.get('/me/health/diary', queryParameters: {if (day != null) 'day': _date(day)}),
    (d) => DiaryDay.fromJson(d as Map<String, dynamic>),
  );

  Future<DiaryDay> addFood(EstimatedFood food, {MealType? meal, DateTime? day, String source = 'ai'}) => _call(
    () => dio.post(
      '/me/health/diary',
      data: {...food.toJson(), 'source': source, 'meal': ?meal?.name, 'day': ?(day == null ? null : _date(day))},
    ),
    (d) => DiaryDay.fromJson(d as Map<String, dynamic>),
  );

  Future<DiaryDay> addFoodFromProduct(int productId, double grams, {MealType? meal, DateTime? day}) => _call(
    () => dio.post(
      '/me/health/diary/product',
      data: {'product_id': productId, 'grams': grams, 'meal': ?meal?.name, 'day': ?(day == null ? null : _date(day))},
    ),
    (d) => DiaryDay.fromJson(d as Map<String, dynamic>),
  );

  Future<void> deleteFood(int entryId) => _call(() => dio.delete('/me/health/diary/$entryId'), (_) {});

  Future<FoodEstimate> estimateText(String text) => _call(
    () => dio.post(
      '/me/health/estimate',
      data: {'text': text},
      options: Options(receiveTimeout: const Duration(minutes: 2)),
    ),
    (d) => FoodEstimate.fromJson(d as Map<String, dynamic>),
  );

  Future<FoodEstimate> estimatePhoto(List<int> bytes, String filename) => _call(
    () => dio.post(
      '/me/health/estimate-photo',
      data: FormData.fromMap({'file': MultipartFile.fromBytes(bytes, filename: filename)}),
      options: Options(receiveTimeout: const Duration(minutes: 2)),
    ),
    (d) => FoodEstimate.fromJson(d as Map<String, dynamic>),
  );

  Future<List<PantryItem>> pantry(int householdId) => _call(
    () => dio.get('/households/$householdId/pantry'),
    (d) => [for (final p in d as List) PantryItem.fromJson(p as Map<String, dynamic>)],
  );

  Future<Recipes> recipes(int householdId) =>
      _call(() => dio.get('/households/$householdId/recipes'), (d) => Recipes.fromJson(d as Map<String, dynamic>));

  Future<Recipes> makeRecipes(int householdId, {bool regenerate = false}) => _call(
    () => dio.post(
      '/households/$householdId/recipes',
      queryParameters: {'regenerate': regenerate},
      options: Options(receiveTimeout: const Duration(minutes: 3)),
    ),
    (d) => Recipes.fromJson(d as Map<String, dynamic>),
  );

  // ---- где дешевле ----
  Future<ProductPrices> productPrices(int householdId, int productId, {double? lat, double? lon}) => _call(
    () => dio.get('/households/$householdId/products/$productId/prices', queryParameters: {'lat': ?lat, 'lon': ?lon}),
    (d) => ProductPrices.fromJson(d as Map<String, dynamic>),
  );

  Future<Savings> savings(int householdId) => _call(
    () => dio.get('/households/$householdId/prices/savings'),
    (d) => Savings.fromJson(d as Map<String, dynamic>),
  );
}
