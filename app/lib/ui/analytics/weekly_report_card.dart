import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../../l10n/l10n.dart';

/// Еженедельный отчёт «где утекают деньги» — приходит в Telegram по понедельникам,
/// здесь его можно открыть или сформировать вручную.
class WeeklyReportCard extends ConsumerStatefulWidget {
  const WeeklyReportCard({super.key});

  @override
  ConsumerState<WeeklyReportCard> createState() => _WeeklyReportCardState();
}

class _WeeklyReportCardState extends ConsumerState<WeeklyReportCard> {
  bool _busy = false;
  bool _expanded = false;

  Future<void> _generate() async {
    setState(() => _busy = true);
    try {
      final household = await ref.read(currentHouseholdProvider.future);
      await ref.read(apiProvider).weeklyReport(household.id);
      ref.invalidate(reportsProvider);
      if (mounted) setState(() => _expanded = true);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final reports = ref.watch(reportsProvider).value;
    final currency = ref.watch(currentHouseholdProvider).value?.currency ?? 'KZT';
    final text = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    final report = reports?.firstOrNull;

    if (reports == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Card(
        color: scheme.secondaryContainer,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: report == null
              ? Row(
                  children: [
                    Icon(Icons.event_note_outlined, size: 28, color: Theme.of(context).colorScheme.primary),
                    const SizedBox(width: 12),
                    Expanded(child: Text(tr('Разбор прошлой недели: где утекают деньги и как сэкономить'))),
                    _busy
                        ? const SizedBox.square(dimension: 24, child: CircularProgressIndicator(strokeWidth: 2))
                        : FilledButton(onPressed: _generate, child: Text(tr('Отчёт'))),
                  ],
                )
              : _ReportBody(
                  report: report,
                  currency: currency,
                  expanded: _expanded,
                  onToggle: () => setState(() => _expanded = !_expanded),
                  textTheme: text,
                ),
        ),
      ),
    );
  }
}

class _ReportBody extends StatelessWidget {
  const _ReportBody({
    required this.report,
    required this.currency,
    required this.expanded,
    required this.onToggle,
    required this.textTheme,
  });
  final WeeklyReport report;
  final String currency;
  final bool expanded;
  final VoidCallback onToggle;
  final TextTheme textTheme;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onToggle,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: Text(tr('Неделя {0}', [report.title]), style: textTheme.labelLarge)),
            Icon(expanded ? Icons.expand_less : Icons.expand_more),
          ],
        ),
        const SizedBox(height: 4),
        Text(report.headline, style: textTheme.titleMedium),
        if (expanded) ...[
          const SizedBox(height: 8),
          Text(report.summary),
          for (final i in report.insights) ...[
            const SizedBox(height: 12),
            Text(i.title, style: textTheme.titleSmall),
            Text(i.text),
            if (i.saving != null && i.saving! > 0)
              Text(tr('≈ {0} в месяц', [money(i.saving, currency, round: true)]), style: textTheme.bodySmall),
          ],
          const SizedBox(height: 12),
          Text(tr('Совет: {0}', [report.tip])),
        ],
      ],
    ),
  );
}
