import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../design/categories.dart';
import '../widgets.dart';
import 'dialogs.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

Color levelColor(BuildContext context, BudgetLevel level) => switch (level) {
  BudgetLevel.ok => const Color(0xFF2E9E5B),
  BudgetLevel.warning => const Color(0xFFE0A100),
  BudgetLevel.over => Theme.of(context).colorScheme.error,
};

class BudgetsTab extends ConsumerWidget {
  const BudgetsTab({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final household = ref.watch(currentHouseholdProvider).value;
    final budgets = ref.watch(budgetsProvider);
    final canManage = household?.myRole.canManage ?? false;
    final currency = household?.currency ?? 'KZT';

    return Scaffold(
      floatingActionButton: canManage
          ? FloatingActionButton.extended(
              heroTag: 'budget',
              onPressed: () => _create(context, ref, budgets.value),
              icon: const Icon(Icons.add),
              label: Text(tr('Лимит')),
            )
          : null,
      body: budgets.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(budgetsProvider)),
        data: (b) => RefreshIndicator(
          onRefresh: () => ref.refresh(budgetsProvider.future),
          child: b.items.isEmpty
              ? ListView(
                  children: [
                    const SizedBox(height: 60),
                    EmptyView(
                      icon: Icons.speed,
                      title: tr('Лимиты не заданы'),
                      subtitle: canManage
                          ? tr(
                              'Задайте, сколько семья готова тратить в месяц — на всё или на отдельные категории. Мы предупредим в Telegram на 80% и 100%.',
                            )
                          : tr('Лимиты настраивает владелец или администратор семьи.'),
                    ),
                  ],
                )
              : ListView(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
                  children: [
                    const LeftoverCard(),
                    Text(_monthTitle(b.month), style: Theme.of(context).textTheme.titleMedium),
                    const SizedBox(height: 8),
                    for (final s in b.items) ...[
                      _BudgetCard(
                        status: s,
                        label: budgetLabel(ref.watch(categoriesBySlugProvider), s),
                        currency: currency,
                        onTap: canManage ? () => _edit(context, ref, s) : null,
                      ),
                      const SizedBox(height: 12),
                    ],
                  ],
                ),
        ),
      ),
    );
  }

  static String _monthTitle(String month) {
    final parts = month.split('-');
    final title = DateFormat('LLLL y', localeCode).format(DateTime(int.parse(parts[0]), int.parse(parts[1])));
    return title[0].toUpperCase() + title.substring(1);
  }

  Future<void> _create(BuildContext context, WidgetRef ref, Budgets? current) async {
    final categories = await ref.read(categoriesProvider.future);
    if (!context.mounted) return;
    final taken = {for (final s in current?.items ?? const <BudgetStatus>[]) s.categoryId};
    final result = await showDialog<(int?, double)>(
      context: context,
      builder: (_) => _BudgetDialog(categories: categories, taken: taken),
    );
    if (result == null) return;
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).createBudget(household.id, result.$1, result.$2);
      ref.invalidate(budgetsProvider);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  Future<void> _edit(BuildContext context, WidgetRef ref, BudgetStatus s) async {
    final action = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.edit),
              title: Text(tr('Изменить лимит')),
              onTap: () => Navigator.pop(context, 'edit'),
            ),
            ListTile(
              leading: const Icon(Icons.delete_outline),
              title: Text(tr('Удалить лимит')),
              onTap: () => Navigator.pop(context, 'delete'),
            ),
          ],
        ),
      ),
    );
    if (action == null || !context.mounted) return;
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      final api = ref.read(apiProvider);
      if (action == 'delete') {
        if (!context.mounted ||
            !await confirm(context, tr('Удалить лимит?'), '«${budgetLabel(ref.read(categoriesBySlugProvider), s)}»', action: tr('Удалить'))) {
          return;
        }
        await api.deleteBudget(household.id, s.id);
      } else {
        if (!context.mounted) return;
        final limit = await askAmount(context, title: tr('Лимит «{0}»', [budgetLabel(ref.read(categoriesBySlugProvider), s)]), hint: tr('Сумма на месяц'));
        if (limit == null) return;
        await api.updateBudget(household.id, s.id, limit);
      }
      ref.invalidate(budgetsProvider);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}

class _BudgetCard extends StatelessWidget {
  const _BudgetCard({required this.status, required this.label, required this.currency, this.onTap});
  final BudgetStatus status;
  final String label;
  final String currency;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final s = status;
    final text = Theme.of(context).textTheme;
    final color = levelColor(context, s.level);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  CategoryAvatar(s.categorySlug ?? 'other', size: 36),
                  const SizedBox(width: 12),
                  Expanded(child: Text(label, style: text.titleMedium)),
                  Text('${s.percent.round()}%', style: text.titleMedium?.copyWith(color: color)),
                ],
              ),
              const SizedBox(height: 12),
              AnimatedBar(value: s.percent / 100, color: color, background: color.withValues(alpha: 0.15), height: 10),
              const SizedBox(height: 8),
              Text(tr('{0} из {1}', [money(s.spent, currency, round: true), money(s.limit, currency, round: true)])),
              if (s.level == BudgetLevel.over)
                Text(tr('Перерасход {0}', [money(-s.remaining, currency, round: true)]), style: TextStyle(color: color))
              else
                Text(
                  tr('Осталось {0}{1}', [
                    money(s.remaining, currency, round: true),
                    s.dailyAllowance != null ? tr(' · ~{0} в день', [money(s.dailyAllowance, currency, round: true)]) : '',
                  ]),
                  style: text.bodySmall,
                ),
              if (s.forecastOver && s.level != BudgetLevel.over) ...[
                const SizedBox(height: 4),
                Text(
                  tr('При таком темпе за месяц выйдет {0}', [money(s.forecast, currency, round: true)]),
                  style: text.bodySmall?.copyWith(color: levelColor(context, BudgetLevel.warning)),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _BudgetDialog extends StatefulWidget {
  const _BudgetDialog({required this.categories, required this.taken});
  final List<Category> categories;
  final Set<int?> taken;

  @override
  State<_BudgetDialog> createState() => _BudgetDialogState();
}

class _BudgetDialogState extends State<_BudgetDialog> {
  final _form = GlobalKey<FormState>();
  final _amount = TextEditingController();
  late int? _categoryId = widget.taken.contains(null) ? _firstFree() : null;

  int? _firstFree() => widget.categories.where((c) => !widget.taken.contains(c.id)).firstOrNull?.id;

  @override
  void dispose() {
    _amount.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final byId = {for (final c in widget.categories) c.id: c};
    String label(Category c) => c.parentId == null ? c.name : '   ${c.name}';
    return AlertDialog(
      title: Text(tr('Новый лимит')),
      content: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            DropdownButtonFormField<int?>(
              initialValue: _categoryId,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('На что')),
              items: [
                if (!widget.taken.contains(null)) DropdownMenuItem<int?>(value: null, child: Text(tr('Все расходы'))),
                for (final c in widget.categories)
                  if (!widget.taken.contains(c.id) && (c.parentId == null || byId[c.parentId] != null))
                    DropdownMenuItem<int?>(
                      value: c.id,
                      child: Text(label(c), overflow: TextOverflow.ellipsis),
                    ),
              ],
              onChanged: (v) => setState(() => _categoryId = v),
            ),
            const SizedBox(height: 12),
            AmountField(controller: _amount, label: tr('Сумма на месяц')),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Отмена'))),
        FilledButton(
          onPressed: () {
            if (_form.currentState!.validate()) Navigator.pop(context, (_categoryId, parseAmount(_amount.text)!));
          },
          child: Text(tr('Создать')),
        ),
      ],
    );
  }
}

/// «В ноябре вы уложились в лимит — отправьте остаток в копилку».
class LeftoverCard extends ConsumerWidget {
  const LeftoverCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final household = ref.watch(currentHouseholdProvider).value;
    final left = ref.watch(leftoverProvider).value;
    if (household == null || left == null || !left.canTransfer || !household.myRole.canAddReceipts) {
      return const SizedBox.shrink();
    }
    final parts = left.month.split('-');
    final month = capitalize(monthIn(DateTime(int.parse(parts[0]), int.parse(parts[1]))));
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Card(
        color: Theme.of(context).colorScheme.primaryContainer,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(tr('{0} вы уложились в лимит', [month]), style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 4),
              Text(
                tr('Осталось {0}. Отложите их, пока не потратились.', [
                  money(left.amount, household.currency, round: true),
                ]),
              ),
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: () => _transfer(context, ref, left, household.currency),
                icon: const Icon(Icons.savings),
                label: Text(tr('В копилку')),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _transfer(BuildContext context, WidgetRef ref, Leftover left, String currency) async {
    final household = await ref.read(currentHouseholdProvider.future);
    final goals = await ref.read(apiProvider).goals(household.id);
    if (!context.mounted) return;
    if (goals.isEmpty) {
      showError(context, tr('Сначала создайте копилку на вкладке «Копилки»'));
      return;
    }
    final goalId = await showDialog<int>(
      context: context,
      builder: (context) => SimpleDialog(
        title: Text(tr('{0} — в какую копилку?', [money(left.amount, currency, round: true)])),
        children: [
          for (final g in goals)
            SimpleDialogOption(onPressed: () => Navigator.pop(context, g.id), child: Text('${g.emoji} ${g.name}')),
        ],
      ),
    );
    if (goalId == null) return;
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).transferLeftover(household.id, left.month, goalId);
      ref.invalidate(leftoverProvider);
      ref.invalidate(goalsProvider);
      if (context.mounted) showError(context, tr('Готово! {0} в копилке', [money(left.amount, currency, round: true)]));
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}
