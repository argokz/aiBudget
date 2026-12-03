import 'package:material_ui/material_ui.dart';

import 'profile_tab.dart';
import 'recipes_tab.dart';
import 'today_tab.dart';

class HealthScreen extends StatelessWidget {
  const HealthScreen({super.key});

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 3,
        child: Scaffold(
          appBar: AppBar(
            title: const Text('Здоровье'),
            bottom: const TabBar(tabs: [Tab(text: 'Дневник'), Tab(text: 'Рецепты'), Tab(text: 'Профиль')]),
          ),
          body: const TabBarView(children: [TodayTab(), RecipesTab(), ProfileTab()]),
        ),
      );
}
