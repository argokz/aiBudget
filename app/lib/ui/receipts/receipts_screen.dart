import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../design/components.dart';
import '../design/tokens.dart';
import '../widgets.dart';
import 'add_receipt.dart';
import '../../l10n/l10n.dart';

class ReceiptsScreen extends ConsumerStatefulWidget {
  const ReceiptsScreen({super.key});

  @override
  ConsumerState<ReceiptsScreen> createState() => _ReceiptsScreenState();
}

class _ReceiptsScreenState extends ConsumerState<ReceiptsScreen> {
  Timer? _poll;

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  /// Пока есть чеки «в обработке» — обновляем ленту каждые 3 секунды.
  void _schedulePoll(List<Receipt> receipts) {
    final processing = receipts.any((r) => r.status == ReceiptStatus.processing);
    if (processing && _poll == null) {
      _poll = Timer.periodic(const Duration(seconds: 3), (_) => ref.invalidate(receiptsProvider));
    } else if (!processing && _poll != null) {
      _poll!.cancel();
      _poll = null;
      invalidateReceiptData(ref);
    }
  }

  @override
  Widget build(BuildContext context) {
    final receipts = ref.watch(receiptsProvider);
    ref.listen(receiptsProvider, (_, next) => next.whenData(_schedulePoll));

    return Scaffold(
      appBar: AppBar(title: Text(tr('Чеки'))),
      body: AsyncSwitcher(
        value: receipts,
        onRetry: () => ref.invalidate(receiptsProvider),
        loading: const ListSkeleton(header: false, rows: 8),
        data: (list) => RefreshIndicator(
          onRefresh: () async {
            ref.invalidate(receiptsProvider);
            await ref.read(receiptsProvider.future);
          },
          child: list.isEmpty ? const _EmptyReceipts() : ReceiptGroups(receipts: list),
        ),
      ),
    );
  }
}

class _EmptyReceipts extends ConsumerWidget {
  const _EmptyReceipts();

  @override
  Widget build(BuildContext context, WidgetRef ref) => ListView(
    children: [
      const SizedBox(height: 60),
      EmptyView(
        icon: Icons.receipt_long,
        title: tr('Чеков пока нет'),
        subtitle: tr(
          'Сфотографируйте чек или отсканируйте QR-код — разберём покупки по категориям и посчитаем расходы.',
        ),
      ),
      Center(
        child: FilledButton.icon(
          onPressed: () => showAddReceiptSheet(context, ref),
          icon: const Icon(Icons.document_scanner_outlined),
          label: Text(tr('Добавить чек')),
        ),
      ),
    ],
  );
}

/// Лента, сгруппированная по дням: заголовок дня + карточка со строками. Строится лениво.
class ReceiptGroups extends StatelessWidget {
  const ReceiptGroups({super.key, required this.receipts});
  final List<Receipt> receipts;

  @override
  Widget build(BuildContext context) {
    final groups = <(DateTime, List<Receipt>)>[];
    for (final r in receipts) {
      final d = DateTime(r.date.year, r.date.month, r.date.day);
      if (groups.isEmpty || groups.last.$1 != d) groups.add((d, []));
      groups.last.$2.add(r);
    }
    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.xxl),
      itemCount: groups.length,
      itemBuilder: (context, i) {
        final (day, items) = groups[i];
        final total = items.fold<double>(0, (s, r) => s + (r.total ?? 0));
        final currency = items.first.currency;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(Gap.xs, Gap.l, Gap.xs, Gap.s),
              child: Row(
                children: [
                  Expanded(child: Text(dayTitle(day), style: Theme.of(context).textTheme.labelLarge)),
                  MoneyText(total, currency, style: Theme.of(context).textTheme.labelLarge),
                ],
              ),
            ),
            Card(
              child: Column(
                children: [
                  for (final (j, r) in items.indexed) ...[if (j > 0) const Divider(indent: 68), ReceiptTile(r)],
                ],
              ),
            ),
          ],
        );
      },
    );
  }
}

/// Строка чека: аватар магазина, название, время/статус, сумма.
class ReceiptTile extends StatelessWidget {
  const ReceiptTile(this.r, {super.key, this.showDate = false});
  final Receipt r;
  final bool showDate;

  @override
  Widget build(BuildContext context) {
    final processing = r.status == ReceiptStatus.processing;
    final text = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    final hm = '${r.date.hour.toString().padLeft(2, '0')}:${r.date.minute.toString().padLeft(2, '0')}';
    return ListTile(
      leading: processing
          ? const SizedBox.square(
              dimension: 40,
              child: Padding(padding: EdgeInsets.all(10), child: CircularProgressIndicator(strokeWidth: 2)),
            )
          : r.status == ReceiptStatus.failed
          ? Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(13)),
              child: Icon(Icons.error_outline, color: scheme.onErrorContainer),
            )
          : StoreAvatar(r.store?.title),
      title: Text(
        r.store?.title ?? (processing ? tr('Распознаём чек…') : tr('Чек №{0}', [r.id])),
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      ),
      subtitle: Wrap(
        spacing: Gap.s,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(showDate ? dateTime(r.date) : hm, style: text.bodySmall),
          if (r.status != ReceiptStatus.done) StatusChip(r.status),
        ],
      ),
      trailing: MoneyText(r.total, r.currency, style: text.titleMedium),
      onTap: () => context.go('/receipts/${r.id}'),
    );
  }
}

/// Аватар магазина: первая буква сети на цветном фоне (цвет стабилен для названия).
class StoreAvatar extends StatelessWidget {
  const StoreAvatar(this.name, {super.key, this.size = 40});
  final String? name;
  final double size;

  static const _palette = [
    Color(0xFF0E7C66),
    Color(0xFFE07A2E),
    Color(0xFF3A6FD8),
    Color(0xFFC2417A),
    Color(0xFF8A63D2),
    Color(0xFF2F9E9E),
    Color(0xFFB5832A),
    Color(0xFF5A6B7A),
  ];

  @override
  Widget build(BuildContext context) {
    final n = (name ?? '?').trim();
    final color = _palette[n.codeUnits.fold<int>(0, (a, b) => a + b) % _palette.length];
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(color: color.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(size * 0.32)),
      child: Text(
        n.isEmpty ? '?' : n.characters.first.toUpperCase(),
        style: TextStyle(color: color, fontWeight: FontWeight.w700, fontSize: size * 0.42),
      ),
    );
  }
}
