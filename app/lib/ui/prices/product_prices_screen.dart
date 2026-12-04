import 'package:fl_chart/fl_chart.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../core/location.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

/// Где дешевле: цены одного товара в разных магазинах + история того, сколько платили вы.
class ProductPricesScreen extends ConsumerStatefulWidget {
  const ProductPricesScreen({super.key, required this.productId});
  final int productId;

  @override
  ConsumerState<ProductPricesScreen> createState() => _ProductPricesScreenState();
}

class _ProductPricesScreenState extends ConsumerState<ProductPricesScreen> {
  (double, double)? _location;
  bool _locating = false;

  Future<void> _locate() async {
    setState(() => _locating = true);
    final loc = await currentLocation();
    if (!mounted) return;
    setState(() {
      _locating = false;
      _location = loc;
    });
    if (loc == null) showError(context, tr('Не удалось получить геолокацию — разрешите доступ в настройках'));
  }

  @override
  Widget build(BuildContext context) {
    final prices = ref.watch(productPricesProvider((widget.productId, _location?.$1, _location?.$2)));
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';
    return Scaffold(
      appBar: AppBar(title: Text(tr('Где дешевле'))),
      body: prices.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e),
        data: (p) => ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(p.product.name, style: Theme.of(context).textTheme.titleLarge),
            if (p.product.kcal != null)
              Text(tr('{0} ккал / 100 г', [p.product.kcal!.round()]), style: Theme.of(context).textTheme.bodySmall),
            const SizedBox(height: 16),
            _StoresCard(prices: p, currency: currency, located: _location != null),
            if (_location == null)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: _locating ? null : _locate,
                  icon: const Icon(Icons.near_me),
                  label: Text(tr('Показать расстояние до магазинов')),
                ),
              ),
            const SizedBox(height: 16),
            if (p.history.length >= 2) _HistoryCard(history: p.history, currency: currency),
            const SizedBox(height: 12),
            Text(
              tr(
                'Цены других семей показываем анонимно и только если цену в магазине подтвердили не меньше {0} разных семей за последний месяц.',
                [p.minHouseholds],
              ),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}

class _StoresCard extends StatelessWidget {
  const _StoresCard({required this.prices, required this.currency, required this.located});
  final ProductPrices prices;
  final String currency;
  final bool located;

  @override
  Widget build(BuildContext context) {
    final stores = prices.stores;
    final text = Theme.of(context).textTheme;
    if (stores.isEmpty) {
      return Card(child: ListTile(title: Text(tr('Пока нет данных о ценах в магазинах'))));
    }
    final cheapest = stores.first.price;
    final dearest = stores.last.price;
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (stores.length >= 2 && dearest > cheapest)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
                child: Text(
                  tr('Разница до {0}% — {1} на каждой покупке', [
                    ((dearest - cheapest) / dearest * 100).round(),
                    money(dearest - cheapest, currency, round: true),
                  ]),
                  style: text.titleSmall,
                ),
              ),
            for (final (i, s) in stores.indexed)
              ListTile(
                leading: CircleAvatar(
                  backgroundColor: i == 0 && stores.length > 1 ? Theme.of(context).colorScheme.primaryContainer : null,
                  child: i == 0 && stores.length > 1
                      ? const Icon(Icons.thumb_up_alt_outlined, size: 20)
                      : Text('${i + 1}'),
                ),
                title: Text(s.storeName),
                subtitle: Text(
                  [
                    s.mine ? tr('вы покупали') : tr('по данным других семей'),
                    tr('видели {0}', [DateFormat('d MMM', localeCode).format(s.lastSeen)]),
                    if (s.distanceKm != null) tr('{0} км', [s.distanceKm!.toStringAsFixed(1)]),
                    if (s.address != null && !located) s.address!,
                  ].join(' · '),
                ),
                trailing: Text(money(s.price, currency, round: true), style: text.titleMedium),
              ),
          ],
        ),
      ),
    );
  }
}

class _HistoryCard extends StatelessWidget {
  const _HistoryCard({required this.history, required this.currency});
  final List<PricePoint> history;
  final String currency;

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.primary;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(tr('Сколько платили вы'), style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 12),
            SizedBox(
              height: 150,
              child: LineChart(
                LineChartData(
                  gridData: const FlGridData(show: false),
                  borderData: FlBorderData(show: false),
                  titlesData: FlTitlesData(
                    topTitles: const AxisTitles(),
                    rightTitles: const AxisTitles(),
                    leftTitles: AxisTitles(
                      sideTitles: SideTitles(
                        showTitles: true,
                        reservedSize: 44,
                        getTitlesWidget: (v, meta) => SideTitleWidget(
                          meta: meta,
                          child: Text(v.round().toString(), style: const TextStyle(fontSize: 10)),
                        ),
                      ),
                    ),
                    bottomTitles: AxisTitles(
                      sideTitles: SideTitles(
                        showTitles: true,
                        interval: (history.length / 4).ceilToDouble(),
                        getTitlesWidget: (v, meta) {
                          final i = v.toInt();
                          if (i < 0 || i >= history.length) return const SizedBox.shrink();
                          return SideTitleWidget(
                            meta: meta,
                            child: Text(DateFormat('d.MM').format(history[i].at), style: const TextStyle(fontSize: 10)),
                          );
                        },
                      ),
                    ),
                  ),
                  lineTouchData: LineTouchData(
                    touchTooltipData: LineTouchTooltipData(
                      getTooltipItems: (spots) => [
                        for (final s in spots)
                          LineTooltipItem(
                            '${history[s.x.toInt()].storeName}\n${money(s.y, currency)}',
                            const TextStyle(color: Colors.white, fontSize: 12),
                          ),
                      ],
                    ),
                  ),
                  lineBarsData: [
                    LineChartBarData(
                      spots: [for (final (i, p) in history.indexed) FlSpot(i.toDouble(), p.price)],
                      color: color,
                      barWidth: 3,
                      dotData: const FlDotData(show: true),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
