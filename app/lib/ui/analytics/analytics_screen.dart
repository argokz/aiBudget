import 'package:fl_chart/fl_chart.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../theme.dart';
import '../widgets.dart';
import 'savings_card.dart';
import 'weekly_report_card.dart';

class AnalyticsScreen extends ConsumerWidget {
  const AnalyticsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final period = ref.watch(periodProvider);
    final summary = ref.watch(summaryProvider);
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';

    return Scaffold(
      appBar: AppBar(title: const Text('Аналитика')),
      body: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(timeseriesProvider);
          ref.invalidate(reportsProvider);
          ref.invalidate(savingsProvider);
          ref.invalidate(summaryProvider);
          await ref.read(summaryProvider.future);
        },
        child: ListView(padding: const EdgeInsets.all(16), children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(children: [
              for (final p in Period.values)
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    label: Text(p.title),
                    selected: p == period,
                    onSelected: (_) => ref.read(periodProvider.notifier).select(p),
                  ),
                ),
            ]),
          ),
          const SizedBox(height: 16),
          const WeeklyReportCard(),
          const SavingsCard(),
          summary.when(
            skipLoadingOnRefresh: true,
            loading: () => const Padding(
              padding: EdgeInsets.only(top: 80),
              child: Center(child: CircularProgressIndicator()),
            ),
            error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(summaryProvider)),
            data: (s) => s.receipts == 0
                ? const EmptyView(
                    icon: Icons.insights,
                    title: 'За этот период чеков нет',
                    subtitle: 'Добавьте чеки — здесь появятся расходы по категориям, магазинам и членам семьи.',
                  )
                : _SummaryView(summary: s, currency: currency),
          ),
        ]),
      ),
    );
  }
}

class _SummaryView extends ConsumerWidget {
  const _SummaryView({required this.summary, required this.currency});
  final Summary summary;
  final String currency;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = summary;
    final text = Theme.of(context).textTheme;
    final series = ref.watch(timeseriesProvider).value ?? const <SeriesPoint>[];

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(spacing: 12, runSpacing: 12, children: [
        _Stat('Потрачено', money(s.total, currency), big: true),
        _Stat('Чеков', '${s.receipts}'),
        _Stat('Средний чек', money(s.avgReceipt, currency)),
        if (s.impulseTotal > 0) _Stat('⚡ Спонтанно', money(s.impulseTotal, currency)),
        if (s.unplannedTotal > 0) _Stat('🛒 Не по списку', money(s.unplannedTotal, currency)),
      ]),
      const SizedBox(height: 16),
      _Section(
        title: 'По категориям',
        child: Column(children: [
          SizedBox(height: 200, child: _CategoryPie(s.byCategory)),
          const SizedBox(height: 12),
          for (final (i, a) in s.byCategory.indexed) _AmountRow(a, currency, color: chartColors[i % chartColors.length]),
        ]),
      ),
      if (series.length > 1)
        _Section(title: 'Динамика', child: SizedBox(height: 180, child: _SeriesBars(series, currency))),
      if (s.nutrition.kcal > 0)
        _Section(
          title: 'Питание (куплено)',
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(
              '${s.nutrition.kcal.round()} ккал · Б ${s.nutrition.protein.round()} г · '
              'Ж ${s.nutrition.fat.round()} г · У ${s.nutrition.carbs.round()} г',
              style: text.bodyLarge,
            ),
            if (s.nutrition.sugar > 0) Text('Сахар: ${s.nutrition.sugar.round()} г', style: text.bodyMedium),
            if (s.nutrition.unhealthyAmount > 0)
              Text('🍩 На вредную еду: ${money(s.nutrition.unhealthyAmount, currency)}', style: text.bodyMedium),
          ]),
        ),
      if (s.byMember.length > 1)
        _Section(
          title: 'По членам семьи',
          child: Column(children: [for (final a in s.byMember) _AmountRow(a, currency)]),
        ),
      _Section(
        title: 'По магазинам',
        child: Column(children: [for (final a in s.byStore.take(8)) _AmountRow(a, currency)]),
      ),
    ]);
  }
}

class _Stat extends StatelessWidget {
  const _Stat(this.label, this.value, {this.big = false});
  final String label;
  final String value;
  final bool big;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Text(label, style: text.bodySmall),
          Text(value, style: big ? text.headlineSmall : text.titleMedium),
        ]),
      ),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.title, required this.child});
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(title, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 12),
              child,
            ]),
          ),
        ),
      );
}

class _AmountRow extends StatelessWidget {
  const _AmountRow(this.a, this.currency, {this.color});
  final Amount a;
  final String currency;
  final Color? color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          if (color != null) ...[
            Container(width: 12, height: 12, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
            const SizedBox(width: 8),
          ],
          Expanded(child: Text(a.name, overflow: TextOverflow.ellipsis)),
          Text('${(a.share * 100).round()}%', style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(width: 12),
          Text(money(a.amount, currency)),
        ]),
      );
}

class _CategoryPie extends StatelessWidget {
  const _CategoryPie(this.amounts);
  final List<Amount> amounts;

  @override
  Widget build(BuildContext context) => PieChart(PieChartData(
        centerSpaceRadius: 48,
        sectionsSpace: 2,
        sections: [
          for (final (i, a) in amounts.indexed)
            PieChartSectionData(
              value: a.amount,
              color: chartColors[i % chartColors.length],
              radius: 44,
              title: a.share >= 0.08 ? '${(a.share * 100).round()}%' : '',
              titleStyle: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 12),
            ),
        ],
      ));
}

class _SeriesBars extends StatelessWidget {
  const _SeriesBars(this.points, this.currency);
  final List<SeriesPoint> points;
  final String currency;

  String _label(String period) {
    if (period.contains('W')) return period.split('-').last; // 2026-W48 → W48
    final parts = period.split('-');
    return parts.length == 3 ? parts[2] : parts[1]; // день или месяц
  }

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.primary;
    final step = (points.length / 8).ceil();
    return BarChart(BarChartData(
      gridData: const FlGridData(show: false),
      borderData: FlBorderData(show: false),
      titlesData: FlTitlesData(
        leftTitles: const AxisTitles(),
        rightTitles: const AxisTitles(),
        topTitles: const AxisTitles(),
        bottomTitles: AxisTitles(
          sideTitles: SideTitles(
            showTitles: true,
            reservedSize: 24,
            getTitlesWidget: (value, meta) {
              final i = value.toInt();
              if (i % step != 0 || i >= points.length) return const SizedBox.shrink();
              return SideTitleWidget(meta: meta, child: Text(_label(points[i].period), style: const TextStyle(fontSize: 10)));
            },
          ),
        ),
      ),
      barTouchData: BarTouchData(
        touchTooltipData: BarTouchTooltipData(
          getTooltipItem: (group, _, rod, _) => BarTooltipItem(
            '${points[group.x].period}\n${money(rod.toY, currency)}',
            const TextStyle(color: Colors.white, fontSize: 12),
          ),
        ),
      ),
      barGroups: [
        for (final (i, p) in points.indexed)
          BarChartGroupData(x: i, barRods: [
            BarChartRodData(
              toY: p.amount,
              color: color,
              width: points.length > 20 ? 6 : 14,
              borderRadius: BorderRadius.circular(3),
            ),
          ]),
      ],
    ));
  }
}
