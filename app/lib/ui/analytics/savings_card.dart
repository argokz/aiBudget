import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../state/data.dart';
import '../design/tokens.dart';
import '../../l10n/l10n.dart';

/// «Можно экономить ~N ₸ в месяц»: часто покупаемые товары, которые в другом магазине дешевле.
/// Сначала 2 строки (чтобы не перегружать экран), остальное — по кнопке.
class SavingsCard extends ConsumerStatefulWidget {
  const SavingsCard({super.key, this.limit = 2});
  final int limit;

  @override
  ConsumerState<SavingsCard> createState() => _SavingsCardState();
}

class _SavingsCardState extends ConsumerState<SavingsCard> {
  bool _all = false;

  @override
  Widget build(BuildContext context) {
    final savings = ref.watch(savingsProvider).value;
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';
    if (savings == null || savings.items.isEmpty) return const SizedBox.shrink();
    final text = Theme.of(context).textTheme;
    final shown = _all ? savings.items : savings.items.take(widget.limit).toList();
    return Padding(
      padding: const EdgeInsets.only(bottom: Gap.l),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: Gap.s),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(Gap.l, Gap.s, Gap.l, 0),
                child: Row(
                  children: [
                    Icon(Icons.lightbulb_outline, color: Theme.of(context).colorScheme.primary),
                    const SizedBox(width: Gap.s),
                    Expanded(
                      child: Text(
                        tr('Можно экономить ~{0} в месяц', [money(savings.totalMonthly, currency, round: true)]),
                        style: text.titleMedium,
                      ),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(Gap.l, 2, Gap.l, Gap.xs),
                child: Text(tr('Те же товары в других магазинах дешевле'), style: text.bodySmall),
              ),
              AnimatedSize(
                duration: Motion.of(context, Motion.normal),
                curve: Motion.curve,
                alignment: Alignment.topCenter,
                child: Column(
                  children: [
                    for (final s in shown)
                      ListTile(
                        dense: true,
                        title: Text(s.productName, maxLines: 1, overflow: TextOverflow.ellipsis),
                        subtitle: Text(tr('в {0} на {1}% дешевле', [s.best.storeName, s.diffPct.round()])),
                        trailing: Text(tr('~{0}/мес', [money(s.monthlySaving, currency, round: true)])),
                        onTap: () => context.push('/product/${s.productId}'),
                      ),
                  ],
                ),
              ),
              if (savings.items.length > widget.limit)
                Padding(
                  padding: const EdgeInsets.only(left: Gap.s),
                  child: TextButton(
                    onPressed: () => setState(() => _all = !_all),
                    child: Text(_all ? tr('Свернуть') : tr('Ещё {0}', [savings.items.length - widget.limit])),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
