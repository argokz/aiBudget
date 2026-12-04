import 'dart:async';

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

/// «Хочу купить»: желание «остывает» 24–168 часов. Передумал — сумма уходит в копилку.
class WishlistTab extends ConsumerStatefulWidget {
  const WishlistTab({super.key, this.now});

  /// Для тестов: фиксированное «сейчас».
  final DateTime Function()? now;

  @override
  ConsumerState<WishlistTab> createState() => _WishlistTabState();
}

class _WishlistTabState extends ConsumerState<WishlistTab> {
  Timer? _tick;

  DateTime get _now => (widget.now ?? DateTime.now)();

  @override
  void initState() {
    super.initState();
    // обновляем таймеры «осталось подумать» раз в минуту
    _tick = Timer.periodic(const Duration(minutes: 1), (_) => mounted ? setState(() {}) : null);
  }

  @override
  void dispose() {
    _tick?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final household = ref.watch(currentHouseholdProvider).value;
    final wishlist = ref.watch(wishlistProvider);
    final currency = household?.currency ?? 'KZT';
    final text = Theme.of(context).textTheme;

    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        heroTag: 'wish',
        onPressed: _add,
        icon: const Icon(Icons.add),
        label: Text(tr('Хочу')),
      ),
      body: wishlist.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(wishlistProvider)),
        data: (w) {
          final pending = w.items.where((i) => i.decision == null).toList();
          final decided = w.items.where((i) => i.decision != null).toList();
          return RefreshIndicator(
            onRefresh: () => ref.refresh(wishlistProvider.future),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
              children: [
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.emoji_events_outlined, size: 32),
                    title: Text(tr('Сэкономлено отказами: {0}', [money(w.savedByRefusals, currency)])),
                    subtitle: Text(
                      tr('Хочется что-то купить? Запишите и подождите — если желание не пройдёт, покупка того стоит.'),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                if (pending.isEmpty && decided.isEmpty)
                  EmptyView(icon: Icons.hourglass_empty, title: tr('Список желаний пуст')),
                if (pending.isNotEmpty) ...[
                  Text(tr('Думаем'), style: text.titleMedium),
                  for (final item in pending) _PendingWish(item: item, currency: currency, now: _now),
                ],
                if (decided.isNotEmpty) ...[
                  const SizedBox(height: 16),
                  Text(tr('Решено'), style: text.titleMedium),
                  for (final item in decided)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(
                        item.decision == WishDecision.refused
                            ? Icons.check_circle_outline
                            : Icons.shopping_bag_outlined,
                      ),
                      title: Text(item.title),
                      subtitle: Text(item.decision == WishDecision.refused ? tr('Передумали') : tr('Купили')),
                      trailing: Text(money(item.price, currency)),
                    ),
                ],
              ],
            ),
          );
        },
      ),
    );
  }

  Future<void> _add() async {
    final result = await showDialog<(String, double, int)>(context: context, builder: (_) => const _WishDialog());
    if (result == null) return;
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).addWish(household.id, result.$1, result.$2, result.$3);
      ref.invalidate(wishlistProvider);
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }
}

String waitText(Duration left) {
  if (left.inHours >= 24) return tr('подумать ещё {0} д {1} ч', [left.inDays, left.inHours % 24]);
  if (left.inHours >= 1) return tr('подумать ещё {0} ч', [left.inHours]);
  return tr('подумать ещё {0} мин', [left.inMinutes.clamp(1, 59)]);
}

class _PendingWish extends ConsumerWidget {
  const _PendingWish({required this.item, required this.currency, required this.now});
  final Wish item;
  final String currency;
  final DateTime now;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final ready = item.isReady(now);
    final total = Duration(hours: item.coolOffHours).inSeconds;
    final passed = now.difference(item.createdAt).inSeconds.clamp(0, total);
    return Card(
      margin: const EdgeInsets.only(top: 8),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(child: Text(item.title, style: Theme.of(context).textTheme.titleMedium)),
                Text(money(item.price, currency), style: Theme.of(context).textTheme.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            LinearProgressIndicator(value: total == 0 ? 1 : passed / total),
            const SizedBox(height: 4),
            Text(ready ? tr('Время подумать прошло — решайте') : '⏳ ${waitText(item.readyAt.difference(now))}'),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: FilledButton.icon(
                    onPressed: () => _refuse(context, ref),
                    icon: const Icon(Icons.savings),
                    label: Text(tr('Передумал')),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton(onPressed: () => _buy(context, ref, ready), child: Text(tr('Купил'))),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _refuse(BuildContext context, WidgetRef ref) async {
    final household = await ref.read(currentHouseholdProvider.future);
    final goals = household.myRole.canAddReceipts ? await ref.read(apiProvider).goals(household.id) : const <Goal>[];
    if (!context.mounted) return;
    int? goalId;
    if (goals.isNotEmpty) {
      final choice = await showDialog<int>(
        context: context,
        builder: (context) => SimpleDialog(
          title: Text(tr('Отложить {0} в копилку?', [money(item.price, currency)])),
          children: [
            for (final g in goals)
              SimpleDialogOption(onPressed: () => Navigator.pop(context, g.id), child: Text('${g.emoji} ${g.name}')),
            SimpleDialogOption(onPressed: () => Navigator.pop(context, 0), child: Text(tr('Не откладывать'))),
          ],
        ),
      );
      if (choice == null) return;
      goalId = choice == 0 ? null : choice;
    }
    if (!context.mounted) return;
    await _decide(context, ref, WishDecision.refused, goalId: goalId);
  }

  Future<void> _buy(BuildContext context, WidgetRef ref, bool ready) async {
    if (!ready &&
        !await confirm(
          context,
          tr('Не дождались?'),
          tr('Правило «подумать» помогает избежать спонтанных покупок. Купить всё равно?'),
          action: tr('Купил'),
        )) {
      return;
    }
    if (!context.mounted) return;
    await _decide(context, ref, WishDecision.bought, force: !ready);
  }

  Future<void> _decide(BuildContext context, WidgetRef ref, WishDecision d, {int? goalId, bool force = false}) async {
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).decideWish(household.id, item.id, d, goalId: goalId, force: force);
      ref.invalidate(wishlistProvider);
      if (goalId != null) ref.invalidate(goalsProvider);
      if (context.mounted && d == WishDecision.refused) {
        showError(
          context,
          goalId != null ? tr('Отлично! {0} — в копилке', [money(item.price, currency)]) : tr('Отличное решение!'),
        );
      }
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}

class _WishDialog extends StatefulWidget {
  const _WishDialog();

  @override
  State<_WishDialog> createState() => _WishDialogState();
}

class _WishDialogState extends State<_WishDialog> {
  final _form = GlobalKey<FormState>();
  final _title = TextEditingController();
  final _price = TextEditingController();
  int _hours = 24;

  @override
  void dispose() {
    _title.dispose();
    _price.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(tr('Хочу купить')),
    content: Form(
      key: _form,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TextFormField(
            controller: _title,
            autofocus: true,
            decoration: InputDecoration(labelText: tr('Что')),
            validator: (v) => (v ?? '').trim().isEmpty ? tr('Что хотите купить?') : null,
          ),
          const SizedBox(height: 12),
          AmountField(controller: _price, label: tr('Цена')),
          const SizedBox(height: 16),
          Text(tr('Подумать')),
          const SizedBox(height: 8),
          SegmentedButton<int>(
            segments: [
              ButtonSegment(value: 24, label: Text(tr('сутки'))),
              ButtonSegment(value: 72, label: Text(tr('3 дня'))),
              ButtonSegment(value: 168, label: Text(tr('неделю'))),
            ],
            selected: {_hours},
            onSelectionChanged: (s) => setState(() => _hours = s.first),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Отмена'))),
      FilledButton(
        onPressed: () {
          if (_form.currentState!.validate()) {
            Navigator.pop(context, (_title.text.trim(), parseAmount(_price.text)!, _hours));
          }
        },
        child: Text(tr('Записать')),
      ),
    ],
  );
}
