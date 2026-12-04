import 'package:material_ui/material_ui.dart';

import 'profile_tab.dart';
import 'recipes_tab.dart';
import 'today_tab.dart';
import '../../l10n/l10n.dart';

class HealthScreen extends StatelessWidget {
  const HealthScreen({super.key});

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 3,
    child: Scaffold(
      appBar: AppBar(
        title: Text(tr('Здоровье')),
        bottom: TabBar(
          tabs: [
            Tab(text: tr('Дневник')),
            Tab(text: tr('Рецепты')),
            Tab(text: tr('Профиль')),
          ],
        ),
      ),
      body: const TabBarView(children: [TodayTab(), RecipesTab(), ProfileTab()]),
    ),
  );
}
