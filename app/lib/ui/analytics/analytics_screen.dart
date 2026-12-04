import 'package:fl_chart/fl_chart.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../design/categories.dart';
import '../design/components.dart';
import '../design/tokens.dart';
import '../theme.dart';
import '../widgets.dart';
import '../../l10n/l10n.dart';

class AnalyticsScreen extends ConsumerWidget {
  const AnalyticsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final period = ref.watch(periodProvider);
    final summary = ref.watch(summaryProvider);
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';

    return Scaffold(
      appBar: AppBar(title: Text(tr('Аналитика'))),
      body: Column(
        children: [
          SizedBox(
            height: 48,
            child: ListView(
              scrollDirection: Axis.horizontal,
              padding: Gap.screen,
              children: [
                for (final p in Period.values)
                  Padding(
                    padding: const EdgeInsets.only(right: Gap.s),
                    child: ChoiceChip(
                      label: Text(p.title),
                      selected: p == period,
                      showCheckmark: false,
                      onSelected: (_) => ref.read(periodProvider.notifier).select(p),
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: AsyncSwitcher(
              value: summary,
              onRetry: () => ref.invalidate(summaryProvider),
              data: (s) => RefreshIndicator(
                onRefresh: () async {
                  ref.invalidate(timeseriesProvider);
                  ref.invalidate(summaryProvider);
                  await ref.read(summaryProvider.future);
                },
                child: s.receipts == 0
                    ? ListView(
                        children: [
                          SizedBox(height: 60),
                          EmptyView(
                            icon: Icons.insights,
                            title: tr('За этот период чеков нет'),
                            subtitle: tr(
                              'Добавьте чеки — здесь появятся расходы по категориям, магазинам и членам семьи.',
                            ),
                          ),
                        ],
                      )
                    : _SummaryView(summary: s, currency: currency),
              ),
            ),
          ),
        ],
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
    final muted = text.bodySmall?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant);
    final series = ref.watch(timeseriesProvider).value ?? const <SeriesPoint>[];

    return ListView(
      padding: const EdgeInsets.fromLTRB(Gap.l, Gap.s, Gap.l, Gap.xxl),
      children: [
        AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(tr('Потрачено'), style: muted),
              MoneyText(s.total, currency, style: text.headlineMedium),
              const SizedBox(height: Gap.xs),
              Text(
                tr('{0} чеков · средний {1}', [s.receipts, money(s.avgReceipt, currency, round: true)]),
                style: muted,
              ),
              if (s.impulseTotal > 0 || s.unplannedTotal > 0) ...[
                const SizedBox(height: Gap.m),
                Wrap(
                  spacing: Gap.s,
                  runSpacing: Gap.s,
                  children: [
                    if (s.impulseTotal > 0) _Pill(tr('Спонтанно {0}', [money(s.impulseTotal, currency, round: true)])),
                    if (s.unplannedTotal > 0)
                      _Pill(tr('Не по списку {0}', [money(s.unplannedTotal, currency, round: true)])),
                  ],
                ),
              ],
            ],
          ),
        ),
        SectionHeader(tr('По категориям')),
        _CategoriesCard(
        amounts: s.byCategory,
        total: s.total,
        currency: currency,
        names: ref.watch(categoriesBySlugProvider),
      ),
        if (series.length > 1) ...[
          SectionHeader(tr('Динамика')),
          AppCard(
            child: RepaintBoundary(child: SizedBox(height: 180, child: _SeriesBars(series, currency))),
          ),
        ],
        if (s.nutrition.kcal > 0) ...[
          SectionHeader(tr('Питание из покупок')),
          AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(tr('{0} ккал', [s.nutrition.kcal.round()]), style: text.titleLarge),
                Text(
                  tr('Б {0} · Ж {1} · У {2} г{3}', [
                    s.nutrition.protein.round(),
                    s.nutrition.fat.round(),
                    s.nutrition.carbs.round(),
                    s.nutrition.sugar > 0 ? tr(' · сахар {0} г', [s.nutrition.sugar.round()]) : '',
                  ]),
                  style: muted,
                ),
                if (s.nutrition.unhealthyAmount > 0) ...[
                  const SizedBox(height: Gap.s),
                  _Pill(tr('На вредную еду {0}', [money(s.nutrition.unhealthyAmount, currency, round: true)])),
                ],
              ],
            ),
          ),
        ],
        if (s.byMember.length > 1) ...[
          SectionHeader(tr('По членам семьи')),
          AppCard(child: Column(children: [for (final a in s.byMember) _AmountRow(a, currency)])),
        ],
        SectionHeader(tr('По магазинам')),
        AppCard(child: Column(children: [for (final a in s.byStore.take(6)) _AmountRow(a, currency)])),
      ],
    );
  }
}

class _Pill extends StatelessWidget {
  const _Pill(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: Gap.m, vertical: 6),
    decoration: BoxDecoration(
      color: Theme.of(context).colorScheme.surfaceContainerHigh,
      borderRadius: BorderRadius.circular(20),
    ),
    child: Text(text, style: Theme.of(context).textTheme.labelMedium),
  );
}

/// Кольцевая диаграмма + список: топ-5 категорий, остальные — по кнопке.
class _CategoriesCard extends StatefulWidget {
  const _CategoriesCard({required this.amounts, required this.total, required this.currency, required this.names});
  final List<Amount> amounts;
  final double total;
  final String currency;
  final Map<String, Category> names;

  @override
  State<_CategoriesCard> createState() => _CategoriesCardState();
}

class _CategoriesCardState extends State<_CategoriesCard> {
  bool _all = false;
  static const _top = 5;

  @override
  Widget build(BuildContext context) {
    final items = _all ? widget.amounts : widget.amounts.take(_top).toList();
    final text = Theme.of(context).textTheme;
    return AppCard(
      child: Column(
        children: [
          RepaintBoundary(
            child: SizedBox(
              height: 170,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  PieChart(
                    PieChartData(
                      centerSpaceRadius: 58,
                      sectionsSpace: 2,
                      sections: [
                        for (final a in widget.amounts)
                          PieChartSectionData(value: a.amount, color: lookFor(a.key).color, radius: 20, title: ''),
                      ],
                    ),
                    duration: Motion.of(context, chartAnimation),
                  ),
                  Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text('${widget.amounts.length}', style: text.titleLarge),
                      Text(tr('категорий'), style: text.bodySmall),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: Gap.m),
          AnimatedSize(
            duration: Motion.of(context, Motion.normal),
            curve: Motion.curve,
            alignment: Alignment.topCenter,
            child: Column(
              children: [
                for (final a in items)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Row(
                      children: [
                        CategoryAvatar(a.key, size: 36),
                        const SizedBox(width: Gap.m),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      categoryLabel(widget.names, a.key, a.name),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  MoneyText(a.amount, widget.currency, style: text.titleSmall),
                                ],
                              ),
                              const SizedBox(height: 6),
                              AnimatedBar(value: a.share, color: lookFor(a.key).color, height: 6),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
          if (widget.amounts.length > _top)
            TextButton(
              onPressed: () => setState(() => _all = !_all),
              child: Text(_all ? tr('Свернуть') : tr('Все категории ({0})', [widget.amounts.length])),
            ),
        ],
      ),
    );
  }
}

class _AmountRow extends StatelessWidget {
  const _AmountRow(this.a, this.currency);
  final Amount a;
  final String currency;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 6),
    child: Row(
      children: [
        Expanded(child: Text(a.name, overflow: TextOverflow.ellipsis)),
        Text('${(a.share * 100).round()}%', style: Theme.of(context).textTheme.bodySmall),
        const SizedBox(width: Gap.m),
        MoneyText(a.amount, currency),
      ],
    ),
  );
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
    return BarChart(
      BarChartData(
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
                return SideTitleWidget(
                  meta: meta,
                  child: Text(_label(points[i].period), style: const TextStyle(fontSize: 10)),
                );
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
            BarChartGroupData(
              x: i,
              barRods: [
                BarChartRodData(
                  toY: p.amount,
                  color: color,
                  width: points.length > 20 ? 6 : 14,
                  borderRadius: BorderRadius.circular(3),
                ),
              ],
            ),
        ],
      ),
    );
  }
}
