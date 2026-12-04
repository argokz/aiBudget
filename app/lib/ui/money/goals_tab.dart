import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import 'dialogs.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

const goalEmojis = ['🎯', '🏖', '🚗', '🏠', '🎓', '💻', '📱', '🛡', '🎁', '💍', '🧸', '✈️'];

class GoalsTab extends ConsumerWidget {
  const GoalsTab({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final household = ref.watch(currentHouseholdProvider).value;
    final goals = ref.watch(goalsProvider);
    final canEdit = household?.myRole.canAddReceipts ?? false;
    final currency = household?.currency ?? 'KZT';

    return Scaffold(
      floatingActionButton: canEdit
          ? FloatingActionButton.extended(
              heroTag: 'goal',
              onPressed: () => _create(context, ref),
              icon: const Icon(Icons.add),
              label: Text(tr('Копилка')),
            )
          : null,
      body: goals.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(goalsProvider)),
        data: (list) => RefreshIndicator(
          onRefresh: () => ref.refresh(goalsProvider.future),
          child: list.isEmpty
              ? ListView(
                  children: [
                    SizedBox(height: 60),
                    EmptyView(
                      icon: Icons.savings,
                      title: tr('Копилок пока нет'),
                      subtitle: tr(
                        'Поставьте цель — отпуск, подушка безопасности, новый телефон — и мы подскажем, сколько откладывать в месяц, чтобы успеть.',
                      ),
                    ),
                  ],
                )
              : ListView(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
                  children: [
                    for (final g in list) ...[
                      GoalCard(goal: g, currency: currency, canEdit: canEdit),
                      const SizedBox(height: 12),
                    ],
                  ],
                ),
        ),
      ),
    );
  }

  Future<void> _create(BuildContext context, WidgetRef ref) async {
    final household = await ref.read(currentHouseholdProvider.future);
    if (!context.mounted) return;
    final created = await showDialog<bool>(
      context: context,
      builder: (_) => _GoalDialog(householdId: household.id),
    );
    if (created == true) ref.invalidate(goalsProvider);
  }
}

class GoalCard extends ConsumerWidget {
  const GoalCard({super.key, required this.goal, required this.currency, required this.canEdit});
  final Goal goal;
  final String currency;
  final bool canEdit;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final g = goal;
    final text = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;

    String plan;
    if (g.achieved) {
      plan = tr('Цель достигнута!');
    } else if (g.monthlyNeeded != null && g.deadline != null) {
      plan = tr('Откладывайте {0} в месяц, чтобы успеть к {1}', [
        money(g.monthlyNeeded, currency),
        dayTitle(g.deadline!),
      ]);
    } else if (g.eta != null) {
      plan = tr('При текущем темпе накопится примерно {0}', [monthYearIn(g.eta!)]);
    } else {
      plan = tr('Пополните копилку — и мы посчитаем, когда цель будет достигнута');
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Text(g.emoji, style: const TextStyle(fontSize: 28)),
                const SizedBox(width: 12),
                Expanded(child: Text(g.name, style: text.titleMedium)),
                if (g.onTrack == false && !g.achieved)
                  Chip(
                    label: Text(tr('Не успеваем')),
                    visualDensity: VisualDensity.compact,
                    backgroundColor: scheme.errorContainer,
                  ),
                if (canEdit)
                  PopupMenuButton<String>(
                    onSelected: (a) => _action(context, ref, a),
                    itemBuilder: (_) => [
                      PopupMenuItem(value: 'withdraw', child: Text(tr('Снять из копилки'))),
                      PopupMenuItem(value: 'archive', child: Text(tr('В архив'))),
                    ],
                  ),
              ],
            ),
            const SizedBox(height: 12),
            AnimatedBar(value: g.percent / 100, height: 12),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: Text(
                    tr('{0} из {1}', [money(g.saved, currency, round: true), money(g.target, currency, round: true)]),
                  ),
                ),
                Text('${g.percent.round()}%', style: text.titleSmall),
              ],
            ),
            const SizedBox(height: 4),
            Text(plan, style: text.bodySmall),
            if (canEdit && !g.achieved) ...[
              const SizedBox(height: 12),
              FilledButton.tonalIcon(
                onPressed: () => _action(context, ref, 'add'),
                icon: const Icon(Icons.add),
                label: Text(tr('Пополнить')),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Future<void> _action(BuildContext context, WidgetRef ref, String action) async {
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      final api = ref.read(apiProvider);
      if (!context.mounted) return;
      switch (action) {
        case 'add':
          final amount = await askAmount(
            context,
            title: '${goal.emoji} ${goal.name}',
            hint: tr('Сколько отложить'),
            action: tr('Отложить'),
          );
          if (amount == null) return;
          await api.contribute(household.id, goal.id, amount);
        case 'withdraw':
          final amount = await askAmount(
            context,
            title: tr('Снять из копилки'),
            hint: tr('В копилке {0}', [money(goal.saved, currency)]),
            action: tr('Снять'),
          );
          if (amount == null) return;
          await api.contribute(household.id, goal.id, -amount, note: tr('Снятие'));
        case 'archive':
          if (!await confirm(context, tr('Убрать копилку в архив?'), tr('«{0}» исчезнет из списка.', [goal.name]))) {
            return;
          }
          await api.updateGoal(household.id, goal.id, {'archived': true});
      }
      ref.invalidate(goalsProvider);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}

class _GoalDialog extends ConsumerStatefulWidget {
  const _GoalDialog({required this.householdId});
  final int householdId;

  @override
  ConsumerState<_GoalDialog> createState() => _GoalDialogState();
}

class _GoalDialogState extends ConsumerState<_GoalDialog> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _target = TextEditingController();
  String _emoji = goalEmojis.first;
  DateTime? _deadline;
  bool _busy = false;

  @override
  void dispose() {
    _name.dispose();
    _target.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _deadline ?? DateTime(now.year, now.month + 6, now.day),
      firstDate: now.add(const Duration(days: 1)),
      lastDate: DateTime(now.year + 30),
      helpText: tr('К какой дате накопить'),
    );
    if (picked != null) setState(() => _deadline = picked);
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref
          .read(apiProvider)
          .createGoal(
            widget.householdId,
            name: _name.text.trim(),
            emoji: _emoji,
            target: parseAmount(_target.text)!,
            deadline: _deadline,
          );
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        showError(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('Новая копилка')),
      content: Form(
        key: _form,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 4,
                children: [
                  for (final e in goalEmojis)
                    ChoiceChip(
                      label: Text(e, style: const TextStyle(fontSize: 18)),
                      selected: e == _emoji,
                      showCheckmark: false,
                      onSelected: (_) => setState(() => _emoji = e),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _name,
                decoration: InputDecoration(labelText: tr('На что копим')),
                validator: (v) => (v ?? '').trim().isEmpty ? tr('Введите название') : null,
              ),
              const SizedBox(height: 12),
              AmountField(controller: _target, label: tr('Сколько нужно')),
              const SizedBox(height: 8),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.event),
                title: Text(_deadline == null ? tr('Без срока') : tr('До {0}', [dayTitle(_deadline!)])),
                trailing: _deadline == null
                    ? null
                    : IconButton(icon: const Icon(Icons.close), onPressed: () => setState(() => _deadline = null)),
                onTap: _pickDate,
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context), child: Text(tr('Отмена'))),
        FilledButton(onPressed: _busy ? null : _save, child: Text(tr('Создать'))),
      ],
    );
  }
}
