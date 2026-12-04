import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import 'models/models.dart';
import 'state/auth.dart';
import 'ui/analytics/analytics_screen.dart';
import 'ui/auth/login_screen.dart';
import 'ui/design/components.dart';
import 'ui/design/tokens.dart';
import 'ui/family/family_screen.dart';
import 'ui/health/health_screen.dart';
import 'ui/home/home_screen.dart';
import 'ui/money/money_screen.dart';
import 'ui/prices/product_prices_screen.dart';
import 'ui/receipts/add_receipt.dart';
import 'ui/receipts/qr_scan_screen.dart';
import 'ui/receipts/receipt_detail_screen.dart';
import 'ui/receipts/receipts_screen.dart';
import 'ui/widgets.dart';
import 'l10n/l10n.dart';

const homePath = '/home';

final routerProvider = Provider<GoRouter>((ref) {
  final auth = ValueNotifier<AsyncValue<User?>>(const AsyncLoading());
  ref.listen(authProvider, (_, next) => auth.value = next, fireImmediately: true);
  ref.onDispose(auth.dispose);

  return GoRouter(
    initialLocation: homePath,
    refreshListenable: auth,
    redirect: (context, state) {
      final loc = state.matchedLocation;
      // Куда пользователь шёл до входа/загрузки — вернём его туда же.
      final rawFrom = state.uri.queryParameters['from'];
      final from = rawFrom != null && rawFrom.startsWith('/') && !rawFrom.startsWith('//') ? rawFrom : null;
      final target = loc == '/login' || loc == '/splash' ? from : state.uri.toString();
      String withFrom(String path) =>
          target == null || target == homePath ? path : '$path?from=${Uri.encodeComponent(target)}';

      final value = auth.value;
      if ((value.isLoading && !value.hasValue) || value.hasError) {
        return loc == '/splash' ? null : withFrom('/splash');
      }
      if (value.value == null) return loc == '/login' ? null : withFrom('/login');
      if (loc == '/login' || loc == '/splash') return from ?? homePath;
      return null;
    },
    routes: [
      GoRoute(path: '/splash', builder: (context, _) => const _Splash()),
      GoRoute(path: '/login', builder: (context, _) => const LoginScreen()),
      GoRoute(path: '/scan', builder: (context, _) => const QrScanScreen()),
      GoRoute(path: '/analytics', builder: (context, _) => const AnalyticsScreen()),
      GoRoute(path: '/family', builder: (context, _) => const FamilyScreen()),
      GoRoute(
        path: '/product/:id',
        builder: (context, state) => ProductPricesScreen(productId: int.parse(state.pathParameters['id']!)),
      ),
      StatefulShellRoute.indexedStack(
        builder: (context, state, shell) => _Shell(shell: shell),
        branches: [
          StatefulShellBranch(
            routes: [GoRoute(path: homePath, builder: (context, _) => const HomeScreen())],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/receipts',
                builder: (context, _) => const ReceiptsScreen(),
                routes: [
                  GoRoute(
                    path: ':id',
                    builder: (context, state) => ReceiptDetailScreen(receiptId: int.parse(state.pathParameters['id']!)),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: '/money',
                builder: (context, state) {
                  final tab = int.tryParse(state.uri.queryParameters['tab'] ?? '') ?? 0;
                  return MoneyScreen(key: ValueKey('money-$tab'), initialTab: tab);
                },
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/health', builder: (context, _) => const HealthScreen())],
          ),
        ],
      ),
    ],
  );
});

/// Нижняя панель: 4 раздела и кнопка «Скан» по центру — главное действие приложения.
class _Shell extends ConsumerWidget {
  const _Shell({required this.shell});
  final StatefulNavigationShell shell;

  static const _scanIndex = 2;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final scheme = Theme.of(context).colorScheme;
    final branch = shell.currentIndex;
    return Scaffold(
      body: Column(
        children: [
          const OfflineBanner(),
          Expanded(child: shell),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        height: 68,
        backgroundColor: Theme.of(context).cardTheme.color,
        indicatorColor: scheme.primaryContainer,
        labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        animationDuration: Motion.of(context, Motion.normal),
        selectedIndex: branch < _scanIndex ? branch : branch + 1,
        onDestinationSelected: (i) {
          if (i == _scanIndex) {
            showAddReceiptSheet(context, ref);
            return;
          }
          final target = i < _scanIndex ? i : i - 1;
          shell.goBranch(target, initialLocation: target == branch);
        },
        destinations: [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: tr('Главная')),
          NavigationDestination(
            icon: Icon(Icons.receipt_long_outlined),
            selectedIcon: Icon(Icons.receipt_long),
            label: tr('Чеки'),
          ),
          NavigationDestination(
            icon: Container(
              width: 52,
              height: 40,
              decoration: BoxDecoration(color: scheme.primary, borderRadius: BorderRadius.circular(16)),
              child: Icon(Icons.document_scanner_outlined, color: scheme.onPrimary),
            ),
            label: tr('Скан'),
            tooltip: tr('Добавить чек'),
          ),
          NavigationDestination(
            icon: Icon(Icons.savings_outlined),
            selectedIcon: Icon(Icons.savings),
            label: tr('Деньги'),
          ),
          NavigationDestination(
            icon: Icon(Icons.favorite_outline),
            selectedIcon: Icon(Icons.favorite),
            label: tr('Здоровье'),
          ),
        ],
      ),
    );
  }
}

class _Splash extends ConsumerWidget {
  const _Splash();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authProvider);
    return Scaffold(
      body: auth.hasError ? ErrorView(auth.error!, onRetry: () => ref.invalidate(authProvider)) : const ListSkeleton(),
    );
  }
}
