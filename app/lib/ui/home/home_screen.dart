import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../analytics/savings_card.dart';
import '../analytics/weekly_report_card.dart';
import '../design/components.dart';
import '../design/tokens.dart';
import '../widgets.dart';
import '../money/budgets_tab.dart' show LeftoverCard;
import '../receipts/add_receipt.dart';
import '../receipts/receipts_screen.dart';
import '../../l10n/l10n.dart';

/// Главная: одним взглядом — сколько потрачено, что важного, последние чеки.
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  Future<void> _refresh(WidgetRef ref) async {
    for (final p in [monthSummaryProvider, budgetsProvider, receiptsProvider, reportsProvider, savingsProvider]) {
      ref.invalidate(p);
    }
    await ref.read(monthSummaryProvider.future);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: RefreshIndicator(
          onRefresh: () => _refresh(ref),
          child: LayoutBuilder(
            builder: (context, constraints) {
              const primary = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _HeroCard(),
                  SizedBox(height: Gap.m),
                  _QuickActions(),
                  SizedBox(height: Gap.l),
                  _RecentReceipts(),
                ],
              );
              const secondary = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [LeftoverCard(), _HealthToday(), WeeklyReportCard(), SavingsCard()],
              );
              return ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: EdgeInsets.fromLTRB(
                  ((constraints.maxWidth - 1080) / 2).clamp(Gap.l, double.infinity),
                  Gap.m,
                  ((constraints.maxWidth - 1080) / 2).clamp(Gap.l, double.infinity),
                  Gap.xxl,
                ),
                children: [
                  const _Header(),
                  const SizedBox(height: Gap.l),
                  if (constraints.maxWidth >= 840)
                    const Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(flex: 3, child: primary),
                        SizedBox(width: Gap.l),
                        Expanded(flex: 2, child: secondary),
                      ],
                    )
                  else ...[
                    primary,
                    const SizedBox(height: Gap.l),
                    secondary,
                  ],
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

String _greeting(DateTime now) => switch (now.hour) {
  >= 5 && < 12 => tr('Доброе утро'),
  >= 12 && < 18 => tr('Добрый день'),
  >= 18 && < 23 => tr('Добрый вечер'),
  _ => tr('Доброй ночи'),
};

class _Header extends ConsumerWidget {
  const _Header();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authProvider).value;
    final household = ref.watch(currentHouseholdProvider).value;
    final text = Theme.of(context).textTheme;
    final name = user?.name.isNotEmpty == true ? user!.name : null;
    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                name == null ? _greeting(DateTime.now()) : '${_greeting(DateTime.now())}, $name',
                style: text.bodyMedium?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
              ),
              Text(
                household?.name ?? 'aiBudget',
                style: text.headlineSmall,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
        IconButton.filledTonal(
          tooltip: tr('Семья и настройки'),
          onPressed: () => context.push('/family'),
          icon: const Icon(Icons.group_outlined),
        ),
      ],
    );
  }
}

/// Главная карточка: траты месяца и общий лимит.
class _HeroCard extends ConsumerWidget {
  const _HeroCard();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final summary = ref.watch(monthSummaryProvider);
    final budgets = ref.watch(budgetsProvider).value;
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';
    final scheme = Theme.of(context).colorScheme;
    final text = Theme.of(context).textTheme;
    final total = budgets?.items.where((b) => b.categoryId == null).firstOrNull;
    final onHero = scheme.onPrimary;

    return Card(
      color: scheme.primary,
      child: InkWell(
        onTap: () => context.push('/analytics'),
        child: Padding(
          padding: const EdgeInsets.all(Gap.xl),
          child: summary.hasError && !summary.hasValue
              ? AppCard(child: ErrorView(summary.error!, onRetry: () => ref.invalidate(monthSummaryProvider)))
              : AnimatedSwitcher(
                  duration: Motion.of(context, Motion.normal),
                  child: !summary.hasValue
                      ? SizedBox(
                          key: const ValueKey('loading'),
                          height: 112,
                          child: Skeleton(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Container(width: 140, height: 14, color: onHero.withValues(alpha: 0.2)),
                                const SizedBox(height: Gap.m),
                                Container(width: 200, height: 34, color: onHero.withValues(alpha: 0.2)),
                              ],
                            ),
                          ),
                        )
                      : Column(
                          key: const ValueKey('data'),
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Expanded(
                                  child: Text(
                                    capitalize(tr('Потрачено {0}', [monthIn(DateTime.now())])),
                                    style: text.bodyMedium?.copyWith(color: onHero.withValues(alpha: 0.85)),
                                  ),
                                ),
                                Icon(Icons.chevron_right, color: onHero.withValues(alpha: 0.85)),
                              ],
                            ),
                            const SizedBox(height: Gap.xs),
                            MoneyText(
                              summary.requireValue.total,
                              currency,
                              style: text.displaySmall?.copyWith(fontWeight: FontWeight.w700, color: onHero),
                            ),
                            const SizedBox(height: Gap.l),
                            if (total != null) ...[
                              AnimatedBar(
                                value: total.percent / 100,
                                color: total.level == BudgetLevel.over ? const Color(0xFFFFB4AB) : onHero,
                                background: onHero.withValues(alpha: 0.22),
                              ),
                              const SizedBox(height: Gap.s),
                              Text(
                                total.level == BudgetLevel.over
                                    ? tr('Лимит {0} превышен', [money(total.limit, currency, round: true)])
                                    : tr('из {0}{1}', [
                                        money(total.limit, currency, round: true),
                                        total.dailyAllowance != null
                                            ? tr(' · ~{0} в день', [money(total.dailyAllowance, currency, round: true)])
                                            : '',
                                      ]),
                                style: text.bodySmall?.copyWith(color: onHero.withValues(alpha: 0.85)),
                              ),
                            ] else
                              Text(
                                tr('{0} чеков · средний {1}', [
                                  summary.requireValue.receipts,
                                  money(summary.requireValue.avgReceipt, currency, round: true),
                                ]),
                                style: text.bodySmall?.copyWith(color: onHero.withValues(alpha: 0.85)),
                              ),
                          ],
                        ),
                ),
        ),
      ),
    );
  }
}

class _QuickActions extends StatelessWidget {
  const _QuickActions();

  @override
  Widget build(BuildContext context) {
    Widget action(IconData icon, String label, VoidCallback onTap) => Expanded(
      child: AppCard(
        onTap: onTap,
        padding: const EdgeInsets.symmetric(vertical: Gap.m),
        child: Column(
          children: [
            Icon(icon, color: Theme.of(context).colorScheme.primary),
            const SizedBox(height: Gap.xs),
            Text(label, style: Theme.of(context).textTheme.labelMedium, maxLines: 1),
          ],
        ),
      ),
    );
    return Row(
      children: [
        action(Icons.checklist, tr('Список'), () => context.go('/money?tab=0')),
        const SizedBox(width: Gap.s),
        action(Icons.savings_outlined, tr('Копилки'), () => context.go('/money?tab=2')),
        const SizedBox(width: Gap.s),
        action(Icons.insights, tr('Аналитика'), () => context.push('/analytics')),
      ],
    );
  }
}

class _HealthToday extends ConsumerWidget {
  const _HealthToday();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final day = ref.watch(todayDiaryProvider).value;
    final target = day?.targets.kcal;
    if (day == null || target == null) return const SizedBox.shrink();
    final text = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: Gap.l),
      child: AppCard(
        onTap: () => context.go('/health'),
        child: Row(
          children: [
            AnimatedRing(
              value: day.kcal / target,
              size: 52,
              stroke: 6,
              color: day.kcal > target ? Theme.of(context).colorScheme.error : null,
              child: const Icon(Icons.restaurant, size: 20),
            ),
            const SizedBox(width: Gap.l),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(tr('Питание сегодня'), style: text.titleSmall),
                  Text(tr('{0} из {1} ккал', [day.kcal.round(), target]), style: text.bodySmall),
                ],
              ),
            ),
            const Icon(Icons.chevron_right),
          ],
        ),
      ),
    );
  }
}

class _RecentReceipts extends ConsumerWidget {
  const _RecentReceipts();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final receipts = ref.watch(receiptsProvider);
    final list = receipts.value;
    if (receipts.hasError && list == null) {
      return AppCard(child: ErrorView(receipts.error!, onRetry: () => ref.invalidate(receiptsProvider)));
    }
    if (list == null) {
      return const Skeleton(
        child: Column(
          children: [
            SizedBox(height: Gap.l),
            Bone(height: 220, radius: Radii.l),
          ],
        ),
      );
    }
    if (list.isEmpty) {
      return AppCard(
        child: Column(
          children: [
            Icon(Icons.document_scanner_outlined, size: 40, color: Theme.of(context).colorScheme.primary),
            const SizedBox(height: Gap.s),
            Text(tr('Добавьте первый чек'), style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: Gap.xs),
            Text(tr('Фото или QR-код — остальное мы разберём сами'), textAlign: TextAlign.center),
            const SizedBox(height: Gap.m),
            FilledButton(onPressed: () => showAddReceiptSheet(context, ref), child: Text(tr('Сканировать'))),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionHeader(
          tr('Последние чеки'),
          action: tr('Все'),
          onAction: () => context.go('/receipts'),
          padding: const EdgeInsets.fromLTRB(Gap.xs, 0, 0, Gap.s),
        ),
        Card(
          child: Column(
            children: [
              for (final (i, r) in list.take(5).indexed) ...[
                if (i > 0) const Divider(indent: 68),
                ReceiptTile(r, showDate: true),
              ],
            ],
          ),
        ),
      ],
    );
  }
}
