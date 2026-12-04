import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../l10n/l10n.dart';
import 'auth.dart';

const _prefsKey = 'lang';

/// Выбран ли язык вручную на этом устройстве (тогда язык из профиля на сервере его не перекрывает).
bool langChosenLocally = false;

/// Язык при запуске: ручной выбор → язык системы (kk/en) → русский.
Future<void> initLang(String systemLanguageCode) async {
  try {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_prefsKey);
    langChosenLocally = saved != null;
    currentLang = AppLang.fromCode(saved ?? systemLanguageCode);
  } catch (_) {
    currentLang = AppLang.fromCode(systemLanguageCode);
  }
}

final langProvider = NotifierProvider<LangNotifier, AppLang>(LangNotifier.new);

class LangNotifier extends Notifier<AppLang> {
  @override
  AppLang build() => currentLang;

  /// [remember] — выбор пользователя: запоминаем на устройстве и сохраняем в профиль (боту и отчётам).
  Future<void> set(AppLang lang, {bool remember = true}) async {
    currentLang = lang;
    state = lang;
    if (!remember) return;
    langChosenLocally = true;
    try {
      (await SharedPreferences.getInstance()).setString(_prefsKey, lang.code);
    } catch (_) {}
    try {
      await ref.read(apiProvider).updateMe(language: lang.code);
    } catch (_) {/* без сети — сохранится при следующей смене */}
  }
}
