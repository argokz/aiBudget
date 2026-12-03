import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

/// Кэш ответов API: память + диск (localStorage в браузере).
///
/// Схема «сначала сохранённое, потом свежее»: при холодном старте экран рисуется мгновенно из кэша,
/// а данные из сети подменяют его, когда придут. Без сети остаются последние данные.
class ResponseCache {
  ResponseCache(this._prefs);

  static Future<ResponseCache> open() async => ResponseCache(await SharedPreferences.getInstance());

  final SharedPreferences? _prefs;
  final _memory = <String, Object?>{};
  final _fresh = <String>{}; // ключи, уже обновлённые из сети в этой сессии
  static const _prefix = 'api-cache:';
  static const _maxBytes = 300 * 1024;

  static String key(String path, Map<String, dynamic>? query) {
    final params = (query ?? const {}).entries.where((e) => e.value != null).map((e) => '${e.key}=${e.value}').toList()
      ..sort();
    return params.isEmpty ? path : '$path?${params.join('&')}';
  }

  Object? read(String key) {
    if (_memory.containsKey(key)) return _memory[key];
    final raw = _prefs?.getString('$_prefix$key');
    if (raw == null) return null;
    try {
      return _memory[key] = jsonDecode(raw);
    } catch (_) {
      return null;
    }
  }

  bool isFresh(String key) => _fresh.contains(key);

  void write(String key, Object? json) {
    _memory[key] = json;
    _fresh.add(key);
    final raw = jsonEncode(json);
    if (raw.length <= _maxBytes) _prefs?.setString('$_prefix$key', raw);
  }

  /// При выходе из аккаунта — чтобы данные семьи не остались на устройстве.
  Future<void> clear() async {
    _memory.clear();
    _fresh.clear();
    final prefs = _prefs;
    if (prefs == null) return;
    for (final k in prefs.getKeys().where((k) => k.startsWith(_prefix)).toList()) {
      await prefs.remove(k);
    }
  }
}
