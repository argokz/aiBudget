import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../state/data.dart';

/// «Можно экономить ~N ₸ в месяц»: часто покупаемые товары, которые в другом магазине дешевле.
class SavingsCard extends ConsumerWidget {
  const SavingsCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final savings = ref.watch(savingsProvider).value;
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';
    if (savings == null || savings.items.isEmpty) return const SizedBox.shrink();
    final text = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: Text('💡 Можно экономить ~${money(savings.totalMonthly, currency, round: true)} в месяц',
                  style: text.titleMedium),
            ),
            const Padding(
              padding: EdgeInsets.fromLTRB(16, 2, 16, 4),
              child: Text('Те же товары, которые вы часто берёте, в других магазинах дешевле'),
            ),
            for (final s in savings.items.take(4))
              ListTile(
                dense: true,
                title: Text(s.productName),
                subtitle: Text('в ${s.best.storeName} на ${s.diffPct.round()}% дешевле'),
                trailing: Text('~${money(s.monthlySaving, currency, round: true)}/мес'),
                onTap: () => context.push('/product/${s.productId}'),
              ),
          ]),
        ),
      ),
    );
  }
}
