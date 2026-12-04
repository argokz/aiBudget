import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../money/dialogs.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

/// Профиль для расчёта нормы: пол, возраст, рост, вес, активность, цель. Данные видит только владелец.
class ProfileTab extends ConsumerWidget {
  const ProfileTab({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final profile = ref.watch(healthProfileProvider);
    return profile.when(
      skipLoadingOnRefresh: true,
      loading: () => const ListSkeleton(header: false),
      error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(healthProfileProvider)),
      data: (p) => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          TargetsCard(targets: p.targets),
          const SizedBox(height: 16),
          const _WeightChart(),
          const SizedBox(height: 16),
          _ProfileForm(key: ValueKey(p.hashCode), profile: p),
        ],
      ),
    );
  }
}

class TargetsCard extends StatelessWidget {
  const TargetsCard({super.key, required this.targets});
  final Targets targets;

  @override
  Widget build(BuildContext context) {
    final t = targets;
    final text = Theme.of(context).textTheme;
    return Card(
      color: Theme.of(context).colorScheme.primaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (!t.ready) ...[
              Text(tr('Норма калорий'), style: text.titleMedium),
              const SizedBox(height: 4),
              Text(tr('Чтобы посчитать, заполните: {0}.', [t.missing.map(tr).join(', ')])),
            ] else ...[
              Text(tr('{0} ккал в день', [t.kcal]), style: text.headlineSmall),
              Text(tr('{0} · Б {1} · Ж {2} · У {3} г', [t.goal.title, t.protein, t.fat, t.carbs])),
              const SizedBox(height: 4),
              Text(
                tr('ИМТ {0} — {1} · расход ~{2} ккал', [t.bmi, tr(t.bmiCategory ?? ''), t.tdee]),
                style: text.bodySmall,
              ),
              if (t.weeksToTarget != null)
                Text(tr('До цели примерно {0} нед. в безопасном темпе', [t.weeksToTarget]), style: text.bodySmall),
            ],
            for (final w in t.warnings) ...[
              const SizedBox(height: 6),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.info_outline, size: 16),
                  const SizedBox(width: 6),
                  Expanded(child: Text(w, style: text.bodySmall)),
                ],
              ),
            ],
            const SizedBox(height: 8),
            Text(t.disclaimer, style: text.labelSmall),
          ],
        ),
      ),
    );
  }
}

class _WeightChart extends ConsumerWidget {
  const _WeightChart();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final history = ref.watch(weightHistoryProvider).value ?? const <WeightPoint>[];
    final color = Theme.of(context).colorScheme.primary;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(child: Text(tr('Вес'), style: Theme.of(context).textTheme.titleMedium)),
                if (history.isNotEmpty)
                  Text(
                    tr('{0} кг', [history.last.weight.toStringAsFixed(1)]),
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                IconButton(
                  tooltip: tr('Записать вес'),
                  icon: const Icon(Icons.add),
                  onPressed: () async {
                    final kg = await askAmount(
                      context,
                      title: tr('Вес сегодня'),
                      action: tr('Записать'),
                      label: tr('Вес'),
                      unit: tr('кг'),
                    );
                    if (kg == null) return;
                    try {
                      await ref.read(apiProvider).addWeight(kg);
                      ref.invalidate(weightHistoryProvider);
                      ref.invalidate(healthProfileProvider);
                      ref.invalidate(diaryProvider);
                      ref.invalidate(todayDiaryProvider);
                    } catch (e) {
                      if (context.mounted) showError(context, e);
                    }
                  },
                ),
              ],
            ),
            if (history.length >= 2)
              SizedBox(
                height: 140,
                child: LineChart(
                  LineChartData(
                    gridData: const FlGridData(show: false),
                    borderData: FlBorderData(show: false),
                    titlesData: FlTitlesData(
                      topTitles: const AxisTitles(),
                      rightTitles: const AxisTitles(),
                      leftTitles: const AxisTitles(sideTitles: SideTitles(showTitles: true, reservedSize: 36)),
                      bottomTitles: AxisTitles(
                        sideTitles: SideTitles(
                          showTitles: true,
                          interval: (history.length / 4).ceilToDouble(),
                          getTitlesWidget: (v, meta) {
                            final i = v.toInt();
                            if (i < 0 || i >= history.length) return const SizedBox.shrink();
                            return SideTitleWidget(
                              meta: meta,
                              child: Text(
                                DateFormat('d.MM').format(history[i].day),
                                style: const TextStyle(fontSize: 10),
                              ),
                            );
                          },
                        ),
                      ),
                    ),
                    lineBarsData: [
                      LineChartBarData(
                        spots: [for (final (i, w) in history.indexed) FlSpot(i.toDouble(), w.weight)],
                        color: color,
                        barWidth: 3,
                        dotData: const FlDotData(show: true),
                      ),
                    ],
                  ),
                ),
              )
            else
              Text(
                tr('Записывайте вес раз в неделю — здесь появится график.'),
                style: Theme.of(context).textTheme.bodySmall,
              ),
          ],
        ),
      ),
    );
  }
}

class _ProfileForm extends ConsumerStatefulWidget {
  const _ProfileForm({super.key, required this.profile});
  final HealthProfile profile;

  @override
  ConsumerState<_ProfileForm> createState() => _ProfileFormState();
}

class _ProfileFormState extends ConsumerState<_ProfileForm> {
  final _form = GlobalKey<FormState>();
  late String? _sex = widget.profile.sex;
  late final _birthYear = TextEditingController(text: widget.profile.birthYear?.toString() ?? '');
  late final _height = TextEditingController(text: widget.profile.heightCm?.round().toString() ?? '');
  late final _weight = TextEditingController(text: widget.profile.weightKg?.toString() ?? '');
  late final _target = TextEditingController(text: widget.profile.targetWeightKg?.toString() ?? '');
  late ActivityLevel _activity = widget.profile.activity;
  late WeightGoal _goal = widget.profile.goal;
  late double _pace = widget.profile.paceKgWeek;
  late bool _tips = widget.profile.tipsEnabled;
  bool _busy = false;

  @override
  void dispose() {
    for (final c in [_birthYear, _height, _weight, _target]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(apiProvider).saveHealthProfile({
        'sex': _sex,
        'birth_year': int.tryParse(_birthYear.text),
        'height_cm': parseAmount(_height.text),
        'weight_kg': parseAmount(_weight.text),
        'activity': _activity.api,
        'goal': _goal.name,
        'target_weight_kg': _goal == WeightGoal.maintain ? null : parseAmount(_target.text),
        'pace_kg_week': _pace,
        'tips_enabled': _tips,
      });
      ref.invalidate(healthProfileProvider);
      ref.invalidate(weightHistoryProvider);
      ref.invalidate(diaryProvider);
      ref.invalidate(todayDiaryProvider);
      if (mounted) showError(context, tr('Профиль сохранён'));
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String? _range(String? v, num min, num max, String what) {
    if (v == null || v.trim().isEmpty) return null;
    final n = parseAmount(v);
    return n == null || n < min || n > max ? tr('Проверьте {0}', [what]) : null;
  }

  @override
  Widget build(BuildContext context) {
    final numbers = [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))];
    return Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(tr('Профиль'), style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Text(tr('Видите только вы — семья эти данные не видит.'), style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 12),
          SegmentedButton<String>(
            showSelectedIcon: false,
            segments: [
              ButtonSegment(value: 'female', label: Text(tr('Женщина'))),
              ButtonSegment(value: 'male', label: Text(tr('Мужчина'))),
            ],
            emptySelectionAllowed: true,
            selected: {?_sex},
            onSelectionChanged: (s) => setState(() => _sex = s.firstOrNull),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: TextFormField(
                  controller: _birthYear,
                  decoration: InputDecoration(labelText: tr('Год рождения')),
                  keyboardType: TextInputType.number,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  validator: (v) => _range(v, 1920, DateTime.now().year - 5, tr('год')),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: TextFormField(
                  controller: _height,
                  decoration: InputDecoration(labelText: tr('Рост'), suffixText: tr('см')),
                  keyboardType: TextInputType.number,
                  inputFormatters: numbers,
                  validator: (v) => _range(v, 90, 250, tr('рост')),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: TextFormField(
                  controller: _weight,
                  decoration: InputDecoration(labelText: tr('Вес'), suffixText: tr('кг')),
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  inputFormatters: numbers,
                  validator: (v) => _range(v, 25, 300, tr('вес')),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<ActivityLevel>(
            initialValue: _activity,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Активность')),
            items: [for (final a in ActivityLevel.values) DropdownMenuItem(value: a, child: Text(a.title))],
            onChanged: (v) => setState(() => _activity = v ?? _activity),
          ),
          const SizedBox(height: 12),
          SegmentedButton<WeightGoal>(
            showSelectedIcon: false,
            segments: [for (final g in WeightGoal.values) ButtonSegment(value: g, label: Text(g.title))],
            selected: {_goal},
            onSelectionChanged: (s) => setState(() => _goal = s.first),
          ),
          if (_goal != WeightGoal.maintain) ...[
            const SizedBox(height: 12),
            TextFormField(
              controller: _target,
              decoration: InputDecoration(labelText: tr('Целевой вес'), suffixText: tr('кг')),
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: numbers,
              validator: (v) => _range(v, 25, 300, tr('целевой вес')),
            ),
            const SizedBox(height: 8),
            Text(tr('Темп: {0} кг в неделю', [_pace.toStringAsFixed(2)])),
            Slider(
              value: _pace,
              min: 0.25,
              max: _goal == WeightGoal.gain ? 0.5 : 1.0,
              divisions: _goal == WeightGoal.gain ? 1 : 3,
              label: tr('{0} кг', [_pace.toStringAsFixed(2)]),
              onChanged: (v) => setState(() => _pace = v),
            ),
          ],
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(tr('Советы «чем заменить»')),
            subtitle: Text(tr('Мягкие подсказки к чекам со сладким, снеками, газировкой')),
            value: _tips,
            onChanged: (v) => setState(() => _tips = v),
          ),
          const SizedBox(height: 8),
          FilledButton(onPressed: _busy ? null : _save, child: Text(tr('Сохранить'))),
        ],
      ),
    );
  }
}
