import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../config.dart';
import '../core/api_client.dart';
import '../core/cache.dart';
import '../models/models.dart';
import 'net.dart';

/// Хранилище токена (Keychain/Keystore на телефоне, зашифрованный storage в браузере).
class TokenStorage {
  TokenStorage([FlutterSecureStorage? storage]) : _storage = storage ?? const FlutterSecureStorage();
  final FlutterSecureStorage _storage;
  static const _key = 'access_token';

  Future<String?> read() => _storage.read(key: _key);
  Future<void> write(String token) => _storage.write(key: _key, value: token);
  Future<void> clear() => _storage.delete(key: _key);
}

final tokenStorageProvider = Provider<TokenStorage>((ref) => TokenStorage());

/// Кэш ответов (подменяется в main после открытия хранилища; в тестах — без кэша).
final cacheProvider = Provider<ResponseCache?>((ref) => null);

final apiProvider = Provider<ApiClient>((ref) {
  final client = ApiClient(apiBaseUrl, cache: ref.watch(cacheProvider));
  client.onUnauthorized = () => ref.read(authProvider.notifier).logout();
  client.onConnectivity = (online) => ref.read(offlineProvider.notifier).set(!online);
  return client;
});

/// Текущий пользователь: null — не вошёл.
class AuthNotifier extends AsyncNotifier<User?> {
  ApiClient get _api => ref.read(apiProvider);
  TokenStorage get _storage => ref.read(tokenStorageProvider);

  @override
  Future<User?> build() async {
    final token = await _storage.read();
    if (token == null) return null;
    _api.token = token;
    try {
      return await _api.me();
    } on ApiException catch (e) {
      if (e.statusCode == 401) {
        await _forget();
        return null;
      }
      // Нет сети: открываем приложение с сохранённым профилем и сохранёнными данными.
      final cached = e.statusCode == null ? ref.read(cacheProvider)?.read(ApiClient.cacheKey('/auth/me', null)) : null;
      if (cached is Map<String, dynamic>) return User.fromJson(cached);
      rethrow; // сохранённого профиля нет — покажем ошибку с кнопкой «Повторить»
    }
  }

  Future<void> login(String email, String password) => _signIn(() => _api.login(email, password));

  Future<void> register(String email, String password, String name) =>
      _signIn(() => _api.register(email, password, name));

  Future<void> _signIn(Future<String> Function() request) async {
    final token = await request(); // ошибка пробрасывается в форму входа
    _api.token = token;
    await _storage.write(token);
    final user = await _api.me();
    state = AsyncData(user);
  }

  Future<void> _forget() async {
    _api.token = null;
    await _storage.clear();
    await ref.read(cacheProvider)?.clear(); // данные семьи не должны остаться на устройстве
  }

  Future<void> logout() async {
    await _forget();
    state = const AsyncData(null);
  }
}

final authProvider = AsyncNotifierProvider<AuthNotifier, User?>(AuthNotifier.new);
