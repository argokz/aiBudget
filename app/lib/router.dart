import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import 'models/models.dart';
import 'state/auth.dart';
import 'ui/analytics/analytics_screen.dart';
import 'ui/auth/login_screen.dart';
import 'ui/family/family_screen.dart';
import 'ui/health/health_screen.dart';
import 'ui/money/money_screen.dart';
import 'ui/prices/product_prices_screen.dart';
import 'ui/receipts/qr_scan_screen.dart';
import 'ui/receipts/receipt_detail_screen.dart';
import 'ui/receipts/receipts_screen.dart';
import 'ui/widgets.dart';

final routerProvider = Provider<GoRouter>((ref) {
  final auth = ValueNotifier<AsyncValue<User?>>(const AsyncLoading());
  ref.listen(authProvider, (_, next) => auth.value = next, fireImmediately: true);
  ref.onDispose(auth.dispose);

  return GoRouter(
    initialLocation: '/receipts',
    refreshListenable: auth,
    redirect: (context, state) {
      final loc = state.matchedLocation;
      // Куда пользователь шёл до входа/загрузки — вернём его туда же.
      final rawFrom = state.uri.queryParameters['from'];
      final from = rawFrom != null && rawFrom.startsWith('/') && !rawFrom.startsWith('//') ? rawFrom : null;
      final target = loc == '/login' || loc == '/splash' ? from : state.uri.toString();
      String withFrom(String path) =>
          target == null || target == '/receipts' ? path : '$path?from=${Uri.encodeComponent(target)}';

      final value = auth.value;
      if ((value.isLoading && !value.hasValue) || value.hasError) {
        return loc == '/splash' ? null : withFrom('/splash');
      }
      if (value.value == null) return loc == '/login' ? null : withFrom('/login');
      if (loc == '/login' || loc == '/splash') return from ?? '/receipts';
      return null;
    },
    routes: [
      GoRoute(path: '/splash', builder: (context, _) => const _Splash()),
      GoRoute(path: '/login', builder: (context, _) => const LoginScreen()),
      GoRoute(path: '/scan', builder: (context, _) => const QrScanScreen()),
      GoRoute(
        path: '/product/:id',
        builder: (context, state) => ProductPricesScreen(productId: int.parse(state.pathParameters['id']!)),
      ),
      StatefulShellRoute.indexedStack(
        builder: (context, state, shell) => _Shell(shell: shell),
        branches: [
          StatefulShellBranch(routes: [
            GoRoute(
              path: '/receipts',
              builder: (context, _) => const ReceiptsScreen(),
              routes: [
                GoRoute(
                  path: ':id',
                  builder: (context, state) =>
                      ReceiptDetailScreen(receiptId: int.parse(state.pathParameters['id']!)),
                ),
              ],
            ),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/analytics', builder: (context, _) => const AnalyticsScreen()),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/money', builder: (context, _) => const MoneyScreen()),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/health', builder: (context, _) => const HealthScreen()),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/family', builder: (context, _) => const FamilyScreen()),
          ]),
        ],
      ),
    ],
  );
});

class _Shell extends StatelessWidget {
  const _Shell({required this.shell});
  final StatefulNavigationShell shell;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: shell,
        bottomNavigationBar: NavigationBar(
          selectedIndex: shell.currentIndex,
          onDestinationSelected: (i) => shell.goBranch(i, initialLocation: i == shell.currentIndex),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.receipt_long_outlined), selectedIcon: Icon(Icons.receipt_long), label: 'Чеки'),
            NavigationDestination(icon: Icon(Icons.pie_chart_outline), selectedIcon: Icon(Icons.pie_chart), label: 'Аналитика'),
            NavigationDestination(icon: Icon(Icons.savings_outlined), selectedIcon: Icon(Icons.savings), label: 'Деньги'),
            NavigationDestination(icon: Icon(Icons.favorite_outline), selectedIcon: Icon(Icons.favorite), label: 'Здоровье'),
            NavigationDestination(icon: Icon(Icons.family_restroom_outlined), selectedIcon: Icon(Icons.family_restroom), label: 'Семья'),
          ],
        ),
      );
}

class _Splash extends ConsumerWidget {
  const _Splash();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authProvider);
    return Scaffold(
      body: auth.hasError
          ? ErrorView(auth.error!, onRetry: () => ref.invalidate(authProvider))
          : const Center(child: CircularProgressIndicator()),
    );
  }
}
