import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'core/cache.dart';
import 'l10n/l10n.dart';
import 'router.dart';
import 'state/auth.dart';
import 'state/lang.dart';
import 'ui/theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final (cache, _, _) = await (
    ResponseCache.open(),
    initializeDateFormatting(),
    initLang(WidgetsBinding.instance.platformDispatcher.locale.languageCode),
  ).wait;
  runApp(ProviderScope(overrides: [cacheProvider.overrideWithValue(cache)], child: const AiBudgetApp()));
}

class AiBudgetApp extends ConsumerWidget {
  const AiBudgetApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final lang = ref.watch(langProvider);
    // Язык не выбран на устройстве — берём из профиля пользователя на сервере;
    // выбран (например, на экране входа) — сохраняем его в профиль, чтобы бот говорил так же.
    ref.listen(authProvider, (_, next) {
      final user = next.value;
      if (user == null || user.language == currentLang.code) return;
      if (langChosenLocally) {
        ref.read(apiProvider).updateMe(language: currentLang.code).ignore();
      } else {
        ref.read(langProvider.notifier).set(AppLang.fromCode(user.language), remember: false);
      }
    });
    return MaterialApp.router(
      // Новый ключ при смене языка перерисовывает весь интерфейс; данные и открытый экран сохраняются.
      key: ValueKey(lang),
      title: 'aiBudget',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(Brightness.light),
      darkTheme: buildTheme(Brightness.dark),
      routerConfig: ref.watch(routerProvider),
      locale: Locale(lang.code),
      supportedLocales: [for (final l in AppLang.values) Locale(l.code)],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
    );
  }
}
