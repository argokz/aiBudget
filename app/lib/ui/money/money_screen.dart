import 'package:material_ui/material_ui.dart';

import 'budgets_tab.dart';
import 'goals_tab.dart';
import 'shopping_tab.dart';
import 'wishlist_tab.dart';
import '../../l10n/l10n.dart';

class MoneyScreen extends StatelessWidget {
  const MoneyScreen({super.key, this.initialTab = 0});
  final int initialTab;

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 4,
    initialIndex: initialTab.clamp(0, 3),
    child: Scaffold(
      appBar: AppBar(
        title: Text(tr('Деньги')),
        bottom: TabBar(
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          tabs: [
            Tab(text: tr('Список')),
            Tab(text: tr('Лимиты')),
            Tab(text: tr('Копилки')),
            Tab(text: tr('Хочу купить')),
          ],
        ),
      ),
      body: const TabBarView(children: [ShoppingTab(), BudgetsTab(), GoalsTab(), WishlistTab()]),
    ),
  );
}
