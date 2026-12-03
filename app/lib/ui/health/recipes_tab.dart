import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../design/components.dart';

/// «Что приготовить из купленного» — рецепты на сегодня по продуктам из чеков семьи.
class RecipesTab extends ConsumerStatefulWidget {
  const RecipesTab({super.key});

  @override
  ConsumerState<RecipesTab> createState() => _RecipesTabState();
}

class _RecipesTabState extends ConsumerState<RecipesTab> {
  bool _busy = false;

  Future<void> _make({bool regenerate = false}) async {
    setState(() => _busy = true);
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).makeRecipes(household.id, regenerate: regenerate);
      ref.invalidate(recipesProvider);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final recipes = ref.watch(recipesProvider);
    final canMake = ref.watch(currentHouseholdProvider).value?.myRole.canAddReceipts ?? false;
    return recipes.when(
      skipLoadingOnRefresh: true,
      loading: () => const ListSkeleton(header: false),
      error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(recipesProvider)),
      data: (r) {
        if (_busy) {
          return const EmptyView(icon: Icons.soup_kitchen, title: 'Подбираю рецепты из купленного…');
        }
        if (!r.ready) {
          return ListView(children: [
            const SizedBox(height: 40),
            EmptyView(
              icon: Icons.soup_kitchen,
              title: r.pantrySize == 0 ? 'Пока не из чего готовить' : 'Что приготовить сегодня?',
              subtitle: r.pantrySize == 0
                  ? 'Сканируйте чеки с продуктами — подскажем рецепты из того, что уже есть дома.'
                  : 'Подберём 3 блюда из ${r.pantrySize} продуктов, купленных за последние 2 недели, — '
                      'чтобы ничего не пропало и не пришлось бежать в магазин.',
            ),
            if (r.pantrySize > 0 && canMake)
              Center(
                child: FilledButton.icon(
                  onPressed: _make,
                  icon: const Icon(Icons.auto_awesome),
                  label: const Text('Подобрать рецепты'),
                ),
              ),
          ]);
        }
        return ListView(padding: const EdgeInsets.all(16), children: [
          for (final recipe in r.recipes) ...[_RecipeCard(recipe), const SizedBox(height: 12)],
          if (canMake)
            Center(
              child: TextButton.icon(
                onPressed: () => _make(regenerate: true),
                icon: const Icon(Icons.refresh),
                label: const Text('Другие рецепты'),
              ),
            ),
        ]);
      },
    );
  }
}

class _RecipeCard extends StatelessWidget {
  const _RecipeCard(this.r);
  final Recipe r;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        title: Text(r.title, style: text.titleMedium),
        subtitle: Text('⏱ ${r.minutes} мин · ${r.kcal} ккал/порция · ${r.servings} порц.'),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Б ${r.protein} · Ж ${r.fat} · У ${r.carbs} г на порцию', style: text.bodySmall),
          const SizedBox(height: 8),
          Text('Есть дома: ${r.uses.join(', ')}'),
          if (r.needToBuy.isNotEmpty) Text('Докупить: ${r.needToBuy.join(', ')}'),
          const SizedBox(height: 8),
          for (final (i, step) in r.steps.indexed)
            Padding(padding: const EdgeInsets.only(bottom: 4), child: Text('${i + 1}. $step')),
          const SizedBox(height: 8),
          Text(r.healthyNote, style: text.bodySmall),
        ],
      ),
    );
  }
}
