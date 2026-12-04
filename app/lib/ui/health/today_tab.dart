import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../money/dialogs.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

/// Дневник питания за день: калории против нормы, БЖУ, записи по приёмам пищи.
class TodayTab extends ConsumerWidget {
  const TodayTab({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final diary = ref.watch(diaryProvider);
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        heroTag: 'food',
        onPressed: () => showAddFoodSheet(context, ref),
        icon: const Icon(Icons.restaurant),
        label: Text(tr('Записать')),
      ),
      body: diary.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(diaryProvider)),
        data: (d) => RefreshIndicator(
          onRefresh: () => ref.refresh(diaryProvider.future),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 96),
            children: [
              _DaySwitcher(day: d.day),
              _KcalCard(day: d),
              const SizedBox(height: 16),
              if (d.entries.isEmpty)
                EmptyView(
                  icon: Icons.restaurant_menu,
                  title: tr('Записей пока нет'),
                  subtitle: tr(
                    'Опишите словами, что съели («тарелка плова и чай с сахаром»), сфотографируйте блюдо или выберите продукт из купленного.',
                  ),
                ),
              for (final meal in MealType.values)
                if (d.entries.any((e) => e.meal == meal)) _MealSection(meal: meal, entries: d.entries),
            ],
          ),
        ),
      ),
    );
  }
}

class _DaySwitcher extends ConsumerWidget {
  const _DaySwitcher({required this.day});
  final DateTime day;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final selected = ref.watch(diaryDayProvider);
    final now = DateTime.now();
    final isToday = DateUtils.isSameDay(day, now);
    final title = isToday ? tr('Сегодня') : DateFormat('EEEE, d MMMM', localeCode).format(day);
    return Row(
      children: [
        IconButton(
          icon: const Icon(Icons.chevron_left),
          onPressed: () => ref.read(diaryDayProvider.notifier).set(day.subtract(const Duration(days: 1))),
        ),
        Expanded(
          child: Text(title, textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium),
        ),
        IconButton(
          icon: const Icon(Icons.chevron_right),
          onPressed: isToday || selected == null
              ? null
              : () {
                  final next = day.add(const Duration(days: 1));
                  ref.read(diaryDayProvider.notifier).set(DateUtils.isSameDay(next, now) ? null : next);
                },
        ),
      ],
    );
  }
}

class _KcalCard extends StatelessWidget {
  const _KcalCard({required this.day});
  final DiaryDay day;

  @override
  Widget build(BuildContext context) {
    final t = day.targets;
    final text = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    final target = t.kcal?.toDouble();
    final over = target != null && day.kcal > target;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            Row(
              children: [
                AnimatedRing(
                  value: target == null ? 0 : day.kcal / target,
                  size: 110,
                  color: over ? scheme.error : scheme.primary,
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(day.kcal.round().toString(), style: text.headlineSmall),
                      Text(target == null ? tr('ккал') : tr('из {0}', [target.round()]), style: text.bodySmall),
                    ],
                  ),
                ),
                const SizedBox(width: 20),
                Expanded(
                  child: Column(
                    children: [
                      _MacroBar(tr('Белки'), day.protein, t.protein, const Color(0xFF3A6FD8)),
                      _MacroBar(tr('Жиры'), day.fat, t.fat, const Color(0xFFE0A100)),
                      _MacroBar(tr('Углеводы'), day.carbs, t.carbs, const Color(0xFF2E9E5B)),
                    ],
                  ),
                ),
              ],
            ),
            if (target != null) ...[
              const SizedBox(height: 12),
              Text(
                over
                    ? tr('Сегодня на {0} ккал больше нормы — ничего страшного, завтра новый день.', [
                        (day.kcal - target).round(),
                      ])
                    : tr('Осталось ~{0} ккал', [(target - day.kcal).round()]),
                style: text.bodySmall,
                textAlign: TextAlign.center,
              ),
            ] else ...[
              const SizedBox(height: 12),
              Text(tr('Заполните профиль — посчитаем вашу норму калорий.'), style: text.bodySmall),
            ],
          ],
        ),
      ),
    );
  }
}

class _MacroBar extends StatelessWidget {
  const _MacroBar(this.label, this.value, this.target, this.color);
  final String label;
  final double value;
  final int? target;
  final Color color;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: Text(label, style: Theme.of(context).textTheme.bodySmall)),
            Text(
              target == null ? tr('{0} г', [value.round()]) : tr('{0} / {1} г', [value.round(), target]),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
        const SizedBox(height: 2),
        AnimatedBar(
          value: target == null || target == 0 ? 0 : value / target!,
          color: color,
          background: color.withValues(alpha: 0.15),
          height: 6,
        ),
      ],
    ),
  );
}

class _MealSection extends ConsumerWidget {
  const _MealSection({required this.meal, required this.entries});
  final MealType meal;
  final List<FoodEntry> entries;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = entries.where((e) => e.meal == meal).toList();
    final kcal = items.fold<double>(0, (s, e) => s + e.kcal);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Row(
            children: [
              Expanded(child: Text(meal.title, style: Theme.of(context).textTheme.titleSmall)),
              Text(tr('{0} ккал', [kcal.round()]), style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
        ),
        for (final e in items)
          Dismissible(
            key: ValueKey('food-${e.id}'),
            direction: DismissDirection.endToStart,
            background: Container(
              color: Theme.of(context).colorScheme.errorContainer,
              alignment: Alignment.centerRight,
              padding: const EdgeInsets.only(right: 24),
              child: const Icon(Icons.delete_outline),
            ),
            onDismissed: (_) async {
              try {
                await ref.read(apiProvider).deleteFood(e.id);
              } catch (err) {
                if (context.mounted) showError(context, err);
              }
              ref.invalidate(diaryProvider);
              ref.invalidate(todayDiaryProvider);
            },
            child: ListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text(e.title),
              subtitle: Text(
                [
                  if (e.grams != null) tr('{0} г', [e.grams!.round()]),
                  tr('Б {0} · Ж {1} · У {2}', [e.protein.round(), e.fat.round(), e.carbs.round()]),
                ].join(' · '),
              ),
              trailing: Text(tr('{0} ккал', [e.kcal.round()])),
            ),
          ),
      ],
    );
  }
}

// ---------------- Добавление еды ----------------

Future<void> showAddFoodSheet(BuildContext context, WidgetRef ref) async {
  final choice = await showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (context) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            leading: const Icon(Icons.edit_note),
            title: Text(tr('Описать словами')),
            subtitle: Text(tr('«Тарелка плова и чай с сахаром»')),
            onTap: () => Navigator.pop(context, 'text'),
          ),
          ListTile(
            leading: const Icon(Icons.photo_camera),
            title: Text(tr('Сфотографировать блюдо')),
            onTap: () => Navigator.pop(context, 'photo'),
          ),
          ListTile(
            leading: const Icon(Icons.kitchen),
            title: Text(tr('Из купленного')),
            subtitle: Text(tr('Продукты из чеков за 2 недели')),
            onTap: () => Navigator.pop(context, 'pantry'),
          ),
        ],
      ),
    ),
  );
  if (choice == null || !context.mounted) return;
  final api = ref.read(apiProvider);
  final day = ref.read(diaryDayProvider);
  try {
    switch (choice) {
      case 'text':
        final text = await askText(context, tr('Что вы съели?'), tr('Например: гречка с курицей и салат'));
        if (text == null || !context.mounted) return;
        await _estimateAndConfirm(context, ref, () => api.estimateText(text), day);
      case 'photo':
        final file = await ImagePicker().pickImage(source: ImageSource.camera, maxWidth: 1600, imageQuality: 85);
        if (file == null || !context.mounted) return;
        final bytes = await file.readAsBytes();
        if (!context.mounted) return;
        await _estimateAndConfirm(context, ref, () => api.estimatePhoto(bytes, file.name), day);
      case 'pantry':
        await _fromPantry(context, ref, day);
    }
  } catch (e) {
    if (context.mounted) showError(context, e);
  }
}

Future<void> _estimateAndConfirm(
  BuildContext context,
  WidgetRef ref,
  Future<FoodEstimate> Function() estimate,
  DateTime? day,
) async {
  final messenger = ScaffoldMessenger.of(context);
  messenger.showSnackBar(SnackBar(content: Text(tr('Считаю калории…')), duration: Duration(seconds: 60)));
  final FoodEstimate result;
  try {
    result = await estimate();
  } finally {
    messenger.hideCurrentSnackBar();
  }
  if (!context.mounted) return;
  if (!result.isFood || result.items.isEmpty) {
    showError(context, tr('Не получилось распознать еду — попробуйте описать подробнее'));
    return;
  }
  final confirmed = await showDialog<List<EstimatedFood>>(
    context: context,
    builder: (_) => _ConfirmEstimateDialog(estimate: result),
  );
  if (confirmed == null || confirmed.isEmpty) return;
  final api = ref.read(apiProvider);
  for (final item in confirmed) {
    await api.addFood(item, day: day);
  }
  ref.invalidate(diaryProvider);
  ref.invalidate(todayDiaryProvider);
}

/// Подтверждение оценки ИИ: можно убрать позицию или поправить граммы (КБЖУ пересчитаются пропорционально).
class _ConfirmEstimateDialog extends StatefulWidget {
  const _ConfirmEstimateDialog({required this.estimate});
  final FoodEstimate estimate;

  @override
  State<_ConfirmEstimateDialog> createState() => _ConfirmEstimateDialogState();
}

class _ConfirmEstimateDialogState extends State<_ConfirmEstimateDialog> {
  late final List<EstimatedFood> _items = List.of(widget.estimate.items);
  late final List<TextEditingController> _grams = [
    for (final i in widget.estimate.items) TextEditingController(text: i.grams.round().toString()),
  ];
  late final List<bool> _keep = List.filled(widget.estimate.items.length, true);

  @override
  void dispose() {
    for (final c in _grams) {
      c.dispose();
    }
    super.dispose();
  }

  EstimatedFood _scaled(int i) {
    final item = _items[i];
    final g = parseAmount(_grams[i].text) ?? item.grams;
    final k = item.grams == 0 ? 1.0 : g / item.grams;
    return EstimatedFood(
      title: item.title,
      grams: g,
      kcal: (item.kcal * k).roundToDouble(),
      protein: (item.protein * k * 10).round() / 10,
      fat: (item.fat * k * 10).round() / 10,
      carbs: (item.carbs * k * 10).round() / 10,
    );
  }

  @override
  Widget build(BuildContext context) {
    final total = [
      for (var i = 0; i < _items.length; i++)
        if (_keep[i]) _scaled(i).kcal,
    ].fold<double>(0, (a, b) => a + b);
    return AlertDialog(
      title: Text(tr('≈ {0} ккал', [total.round()])),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (var i = 0; i < _items.length; i++)
              Row(
                children: [
                  Checkbox(value: _keep[i], onChanged: (v) => setState(() => _keep[i] = v ?? false)),
                  Expanded(child: Text(tr('{0}\n{1} ккал', [_items[i].title, _scaled(i).kcal.round()]))),
                  SizedBox(
                    width: 72,
                    child: TextField(
                      controller: _grams[i],
                      decoration: InputDecoration(suffixText: tr('г'), isDense: true),
                      keyboardType: TextInputType.number,
                      onChanged: (_) => setState(() {}),
                    ),
                  ),
                ],
              ),
            if (widget.estimate.note != null) ...[
              const SizedBox(height: 8),
              Text('ℹ️ ${widget.estimate.note}', style: Theme.of(context).textTheme.bodySmall),
            ],
            if (widget.estimate.confidence == 'low')
              Text(
                tr('Оценка приблизительная — поправьте граммы, если знаете точнее.'),
                style: Theme.of(context).textTheme.bodySmall,
              ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Отмена'))),
        FilledButton(
          onPressed: () => Navigator.pop(context, [
            for (var i = 0; i < _items.length; i++)
              if (_keep[i]) _scaled(i),
          ]),
          child: Text(tr('Записать')),
        ),
      ],
    );
  }
}

Future<void> _fromPantry(BuildContext context, WidgetRef ref, DateTime? day) async {
  final items = (await ref.read(pantryProvider.future)).where((p) => p.kcal100 != null).toList();
  if (!context.mounted) return;
  if (items.isEmpty) {
    showError(context, tr('За 2 недели нет купленных продуктов с калорийностью'));
    return;
  }
  final product = await showModalBottomSheet<PantryItem>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (context) => DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.6,
      builder: (context, controller) => ListView(
        controller: controller,
        children: [
          for (final p in items)
            ListTile(
              title: Text(p.name),
              subtitle: Text(tr('{0} ккал / 100 г', [p.kcal100!.round()])),
              onTap: () => Navigator.pop(context, p),
            ),
        ],
      ),
    ),
  );
  if (product == null || !context.mounted) return;
  final grams = await askAmount(
    context,
    title: product.name,
    hint: product.netWeightG != null
        ? tr('Сколько граммов съели? (упаковка — {0} г)', [product.netWeightG!.round()])
        : tr('Сколько граммов съели?'),
    action: tr('Записать'),
    label: tr('Сколько съели'),
    unit: tr('г'),
  );
  if (grams == null) return;
  await ref.read(apiProvider).addFoodFromProduct(product.productId, grams, day: day);
  ref.invalidate(diaryProvider);
  ref.invalidate(todayDiaryProvider);
}
