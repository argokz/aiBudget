import 'package:material_ui/material_ui.dart';

import 'budgets_tab.dart';
import 'goals_tab.dart';
import 'shopping_tab.dart';
import 'wishlist_tab.dart';

class MoneyScreen extends StatelessWidget {
  const MoneyScreen({super.key, this.initialTab = 0});
  final int initialTab;

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 4,
        initialIndex: initialTab.clamp(0, 3),
        child: Scaffold(
          appBar: AppBar(
            title: const Text('Деньги'),
            bottom: const TabBar(isScrollable: true, tabAlignment: TabAlignment.start, tabs: [
              Tab(text: 'Список'),
              Tab(text: 'Лимиты'),
              Tab(text: 'Копилки'),
              Tab(text: 'Хочу купить'),
            ]),
          ),
          body: const TabBarView(children: [ShoppingTab(), BudgetsTab(), GoalsTab(), WishlistTab()]),
        ),
      );
}
