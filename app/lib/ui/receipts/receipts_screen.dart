import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../widgets.dart';
import 'add_receipt.dart';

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
      ref.invalidate(summaryProvider);
    }
  }

  @override
  Widget build(BuildContext context) {
    final household = ref.watch(currentHouseholdProvider).value;
    final receipts = ref.watch(receiptsProvider);
    ref.listen(receiptsProvider, (_, next) => next.whenData(_schedulePoll));

    return Scaffold(
      appBar: AppBar(title: Text(household?.name ?? 'Чеки')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => showAddReceiptSheet(context, ref),
        icon: const Icon(Icons.add_a_photo),
        label: const Text('Чек'),
      ),
      body: receipts.when(
        skipLoadingOnRefresh: true,
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(receiptsProvider)),
        data: (list) => RefreshIndicator(
          onRefresh: () => ref.refresh(receiptsProvider.future),
          child: list.isEmpty
              ? ListView(children: const [
                  SizedBox(height: 80),
                  EmptyView(
                    icon: Icons.receipt_long,
                    title: 'Чеков пока нет',
                    subtitle: 'Сфотографируйте чек или отсканируйте его QR-код — '
                        'мы разберём покупки по категориям, посчитаем калории и расходы.',
                  ),
                ])
              : _ReceiptList(list),
        ),
      ),
    );
  }
}

class _ReceiptList extends StatelessWidget {
  const _ReceiptList(this.receipts);
  final List<Receipt> receipts;

  @override
  Widget build(BuildContext context) {
    final rows = <Widget>[];
    DateTime? day;
    for (final r in receipts) {
      final d = DateTime(r.date.year, r.date.month, r.date.day);
      if (d != day) {
        day = d;
        rows.add(Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
          child: Text(dayTitle(d), style: Theme.of(context).textTheme.labelLarge),
        ));
      }
      rows.add(_ReceiptTile(r));
    }
    rows.add(const SizedBox(height: 96)); // место под FAB
    return ListView(children: rows);
  }
}

class _ReceiptTile extends StatelessWidget {
  const _ReceiptTile(this.r);
  final Receipt r;

  @override
  Widget build(BuildContext context) {
    final processing = r.status == ReceiptStatus.processing;
    return ListTile(
      leading: CircleAvatar(
        child: processing
            ? const SizedBox.square(dimension: 18, child: CircularProgressIndicator(strokeWidth: 2))
            : Icon(r.status == ReceiptStatus.failed ? Icons.error_outline : Icons.storefront),
      ),
      title: Text(r.store?.title ?? (processing ? 'Распознаём чек…' : 'Чек №${r.id}')),
      subtitle: Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Text(dateTime(r.date)),
        if (r.status != ReceiptStatus.done) StatusChip(r.status),
      ]),
      trailing: Text(money(r.total, r.currency), style: Theme.of(context).textTheme.titleMedium),
      onTap: () => context.go('/receipts/${r.id}'),
    );
  }
}
