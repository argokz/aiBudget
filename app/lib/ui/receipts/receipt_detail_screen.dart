import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import 'receipts_screen.dart' show StoreAvatar;
import '../design/tokens.dart';
import '../design/categories.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

class ReceiptDetailScreen extends ConsumerStatefulWidget {
  const ReceiptDetailScreen({super.key, required this.receiptId});
  final int receiptId;

  @override
  ConsumerState<ReceiptDetailScreen> createState() => _ReceiptDetailScreenState();
}

class _ReceiptDetailScreenState extends ConsumerState<ReceiptDetailScreen> {
  Timer? _poll;

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  void _watchProcessing(Receipt r) {
    if (r.status == ReceiptStatus.processing) {
      _poll ??= Timer.periodic(const Duration(seconds: 2), (_) => ref.invalidate(receiptProvider(widget.receiptId)));
    } else if (_poll != null) {
      _poll!.cancel();
      _poll = null;
      invalidateReceiptData(ref);
    }
  }

  Future<void> _deleteReceipt(Receipt r) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(tr('Удалить чек?')),
        content: Text(tr('Покупки из этого чека исчезнут из аналитики.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Отмена'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(tr('Удалить'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).deleteReceipt(household.id, r.id);
      invalidateReceiptData(ref);
      if (mounted) context.go('/receipts');
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  Future<void> _reprocess(Receipt r) async {
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).reprocessReceipt(household.id, r.id);
      ref.invalidate(receiptProvider(widget.receiptId));
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final receipt = ref.watch(receiptProvider(widget.receiptId));
    ref.listen(receiptProvider(widget.receiptId), (_, next) => next.whenData(_watchProcessing));
    final r = receipt.value;

    return Scaffold(
      appBar: AppBar(
        title: Text(r == null ? tr('Чек') : tr('Чек №{0}', [r.id])),
        actions: [
          if (r != null && (r.status == ReceiptStatus.failed || r.status == ReceiptStatus.needsReview))
            IconButton(
              tooltip: tr('Распознать заново'),
              icon: const Icon(Icons.refresh),
              onPressed: () => _reprocess(r),
            ),
          if (r != null)
            IconButton(
              tooltip: tr('Удалить'),
              icon: const Icon(Icons.delete_outline),
              onPressed: () => _deleteReceipt(r),
            ),
        ],
      ),
      body: receipt.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(receiptProvider(widget.receiptId))),
        data: (r) => r.status == ReceiptStatus.processing
            ? EmptyView(
                icon: Icons.hourglass_top,
                title: tr('Распознаём чек…'),
                subtitle: tr('Обычно это занимает 10–30 секунд. Можно закрыть экран — чек появится в ленте.'),
              )
            : _ReceiptBody(r),
      ),
    );
  }
}

class _ReceiptBody extends ConsumerWidget {
  const _ReceiptBody(this.r);
  final Receipt r;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final text = Theme.of(context).textTheme;
    final categories = {for (final c in ref.watch(categoriesProvider).value ?? const <Category>[]) c.id: c};
    final n = _nutrition(r.items);

    final muted = text.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant);
    final source = switch (r.source) {
      'qr' || 'ofd' => tr('Данные фискального сервиса'),
      'qr_ai' => tr('Распознано с электронной страницы'),
      'vision' => tr('Распознано по фото'),
      'manual' => tr('Введено вручную'),
      _ => null,
    };
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(Gap.l, Gap.s, Gap.l, Gap.xxl),
          children: [
            if (r.status == ReceiptStatus.failed)
              _Banner(icon: Icons.error_outline, text: r.error ?? tr('Не удалось распознать чек'), error: true),
            if (r.status == ReceiptStatus.needsReview && r.reviewNote != null)
              _Banner(icon: Icons.rule, text: r.reviewNote!),
            AppCard(
              child: Column(
                children: [
                  StoreAvatar(r.store?.title, size: 56),
                  const SizedBox(height: Gap.m),
                  Text(
                    r.store?.title ?? tr('Магазин не определён'),
                    style: text.titleLarge,
                    textAlign: TextAlign.center,
                  ),
                  if (r.store?.address != null) Text(r.store!.address!, style: muted, textAlign: TextAlign.center),
                  const SizedBox(height: Gap.m),
                  MoneyText(r.total, r.currency, style: text.headlineMedium, round: false),
                  Text(dateTime(r.date), style: muted),
                  if (source != null) ...[
                    const SizedBox(height: Gap.m),
                    Text(source, style: muted, textAlign: TextAlign.center),
                  ],
                ],
              ),
            ),
            if (r.items.isNotEmpty) ...[
              SectionHeader(tr('Позиции · {0}', [r.items.length])),
              Card(
                child: Column(
                  children: [
                    for (final (i, item) in r.items.indexed) ...[
                      if (i > 0) const Divider(indent: 68),
                      _ItemTile(receipt: r, item: item, category: categories[item.categoryId]),
                    ],
                  ],
                ),
              ),
            ],
            if (n.kcal > 0) ...[
              const SizedBox(height: Gap.m),
              AppCard(
                child: Row(
                  children: [
                    Expanded(child: _Macro(tr('ккал'), n.kcal)),
                    Expanded(child: _Macro(tr('белки, г'), n.protein)),
                    Expanded(child: _Macro(tr('жиры, г'), n.fat)),
                    Expanded(child: _Macro(tr('углев., г'), n.carbs)),
                  ],
                ),
              ),
            ],
            if (r.tips.isNotEmpty) ...[
              const SizedBox(height: Gap.m),
              Card(
                child: ExpansionTile(
                  leading: const Icon(Icons.eco_outlined),
                  title: Text(tr('Советы по покупкам')),
                  childrenPadding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.l),
                  children: [
                    for (final tip in r.tips)
                      Padding(
                        padding: const EdgeInsets.only(top: Gap.s),
                        child: Align(
                          alignment: AlignmentDirectional.centerStart,
                          child: Text(tip.replaceFirst(RegExp(r'^[^\p{L}\p{N}]+', unicode: true), '')),
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _Banner extends StatelessWidget {
  const _Banner({required this.icon, required this.text, this.error = false});
  final IconData icon;
  final String text;
  final bool error;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Material(
        color: error ? scheme.errorContainer : scheme.tertiaryContainer,
        borderRadius: BorderRadius.circular(12),
        child: ListTile(leading: Icon(icon), title: Text(text)),
      ),
    );
  }
}

class _Macro extends StatelessWidget {
  const _Macro(this.label, this.value);
  final String label;
  final double value;

  @override
  Widget build(BuildContext context) => Column(
    children: [
      FittedBox(child: Text(value.round().toString(), style: Theme.of(context).textTheme.titleLarge)),
      Text(label, style: Theme.of(context).textTheme.bodySmall, maxLines: 1, overflow: TextOverflow.ellipsis),
    ],
  );
}

({double kcal, double protein, double fat, double carbs}) _nutrition(List<ReceiptItem> items) {
  double kcal = 0, protein = 0, fat = 0, carbs = 0;
  for (final i in items) {
    final p = i.product;
    if (p == null || !p.isFood || p.kcal == null) continue;
    final grams = i.unit == 'kg' || i.unit == 'l' ? i.quantity * 1000 : i.quantity * (p.netWeightG ?? 0);
    kcal += grams * p.kcal! / 100;
    protein += grams * (p.protein ?? 0) / 100;
    fat += grams * (p.fat ?? 0) / 100;
    carbs += grams * (p.carbs ?? 0) / 100;
  }
  return (kcal: kcal, protein: protein, fat: fat, carbs: carbs);
}

class _ItemTile extends ConsumerWidget {
  const _ItemTile({required this.receipt, required this.item, this.category});
  final Receipt receipt;
  final ReceiptItem item;
  final Category? category;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final health = item.product?.healthScore;
    return ListTile(
      leading: CategoryAvatar(category?.slug),
      title: Text(item.product?.name ?? item.rawName),
      subtitle: Text(
        [
          '${qty(item.quantity)} ${item.unitLabel}',
          if (category != null) category!.name,
          if (item.isImpulse) tr('спонтанно'),
          if (item.planned == false) tr('не из списка'),
          if (health != null && health <= 2) tr('вредно'),
        ].join(' · '),
      ),
      trailing: MoneyText(item.total, receipt.currency, round: false),
      onTap: () => _editItem(context, ref),
    );
  }

  Future<void> _editItem(BuildContext context, WidgetRef ref) async {
    final changes = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _ItemEditor(item: item),
    );
    if (changes == null || changes.isEmpty) return;
    if (changes['prices'] == true) {
      if (context.mounted) context.push('/product/${item.product!.id}');
      return;
    }
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      final api = ref.read(apiProvider);
      if (changes['delete'] == true) {
        await api.deleteItem(household.id, receipt.id, item.id);
      } else {
        await api.updateItem(household.id, receipt.id, item.id, changes);
      }
      ref.invalidate(receiptProvider(receipt.id));
      invalidateReceiptData(ref);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}

class _ItemEditor extends ConsumerStatefulWidget {
  const _ItemEditor({required this.item});
  final ReceiptItem item;

  @override
  ConsumerState<_ItemEditor> createState() => _ItemEditorState();
}

class _ItemEditorState extends ConsumerState<_ItemEditor> {
  late final _name = TextEditingController(text: widget.item.rawName);
  late final _total = TextEditingController(text: widget.item.total.toString());
  late int? _categoryId = widget.item.categoryId;
  late bool _impulse = widget.item.isImpulse;

  @override
  void dispose() {
    _name.dispose();
    _total.dispose();
    super.dispose();
  }

  void _save() {
    final i = widget.item;
    final total = double.tryParse(_total.text.replaceAll(',', '.').replaceAll(' ', ''));
    Navigator.pop(context, <String, dynamic>{
      if (_name.text.trim() != i.rawName && _name.text.trim().isNotEmpty) 'raw_name': _name.text.trim(),
      if (total != null && total != i.total) 'total': total,
      if (_categoryId != i.categoryId) 'category_id': _categoryId,
      if (_impulse != i.isImpulse) 'is_impulse': _impulse,
    });
  }

  @override
  Widget build(BuildContext context) {
    final categories = ref.watch(categoriesProvider).value ?? const <Category>[];
    final byId = {for (final c in categories) c.id: c};
    String label(Category c) => c.parentId == null ? c.name : '${byId[c.parentId]?.name ?? ''} › ${c.name}';

    return Padding(
      padding: EdgeInsets.fromLTRB(16, 0, 16, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: _name,
            decoration: InputDecoration(labelText: tr('Название')),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _total,
            decoration: InputDecoration(labelText: tr('Сумма')),
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<int>(
            initialValue: _categoryId,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Категория')),
            items: [for (final c in categories) DropdownMenuItem(value: c.id, child: Text(label(c)))],
            onChanged: (v) => setState(() => _categoryId = v),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(tr('Спонтанная покупка')),
            value: _impulse,
            onChanged: (v) => setState(() => _impulse = v),
          ),
          if (widget.item.product != null)
            OutlinedButton.icon(
              onPressed: () => Navigator.pop(context, <String, dynamic>{'prices': true}),
              icon: const Icon(Icons.storefront),
              label: Text(tr('Где дешевле')),
            ),
          const SizedBox(height: 8),
          OverflowBar(
            alignment: MainAxisAlignment.spaceBetween,
            overflowAlignment: OverflowBarAlignment.end,
            children: [
              TextButton.icon(
                onPressed: () => Navigator.pop(context, <String, dynamic>{'delete': true}),
                icon: const Icon(Icons.delete_outline),
                label: Text(tr('Удалить позицию')),
              ),
              FilledButton(onPressed: _save, child: Text(tr('Сохранить'))),
            ],
          ),
        ],
      ),
    );
  }
}
