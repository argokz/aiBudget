import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'core/cache.dart';
import 'router.dart';
import 'state/auth.dart';
import 'ui/theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final (cache, _) = await (ResponseCache.open(), initializeDateFormatting('ru')).wait;
  runApp(ProviderScope(overrides: [cacheProvider.overrideWithValue(cache)], child: const AiBudgetApp()));
}

class AiBudgetApp extends ConsumerWidget {
  const AiBudgetApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) => MaterialApp.router(
        title: 'aiBudget',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(Brightness.light),
        darkTheme: buildTheme(Brightness.dark),
        routerConfig: ref.watch(routerProvider),
        locale: const Locale('ru'),
        supportedLocales: const [Locale('ru'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
      );
}
