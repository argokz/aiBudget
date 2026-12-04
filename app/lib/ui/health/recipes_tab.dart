import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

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
          return EmptyView(icon: Icons.soup_kitchen, title: tr('Подбираю рецепты из купленного…'));
        }
        if (!r.ready) {
          return ListView(
            children: [
              const SizedBox(height: 40),
              EmptyView(
                icon: Icons.soup_kitchen,
                title: r.pantrySize == 0 ? tr('Пока не из чего готовить') : tr('Что приготовить сегодня?'),
                subtitle: r.pantrySize == 0
                    ? tr('Сканируйте чеки с продуктами — подскажем рецепты из того, что уже есть дома.')
                    : tr(
                        'Подберём 3 блюда из {0} продуктов, купленных за последние 2 недели, — чтобы ничего не пропало и не пришлось бежать в магазин.',
                        [r.pantrySize],
                      ),
              ),
              if (r.pantrySize > 0 && canMake)
                Center(
                  child: FilledButton.icon(
                    onPressed: _make,
                    icon: const Icon(Icons.auto_awesome),
                    label: Text(tr('Подобрать рецепты')),
                  ),
                ),
            ],
          );
        }
        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            for (final recipe in r.recipes) ...[_RecipeCard(recipe), const SizedBox(height: 12)],
            if (canMake)
              Center(
                child: TextButton.icon(
                  onPressed: () => _make(regenerate: true),
                  icon: const Icon(Icons.refresh),
                  label: Text(tr('Другие рецепты')),
                ),
              ),
          ],
        );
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
        subtitle: Text(tr('⏱ {0} мин · {1} ккал/порция · {2} порц.', [r.minutes, r.kcal, r.servings])),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(tr('Б {0} · Ж {1} · У {2} г на порцию', [r.protein, r.fat, r.carbs]), style: text.bodySmall),
          const SizedBox(height: 8),
          Text(tr('Есть дома: {0}', [r.uses.join(', ')])),
          if (r.needToBuy.isNotEmpty) Text(tr('Докупить: {0}', [r.needToBuy.join(', ')])),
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
