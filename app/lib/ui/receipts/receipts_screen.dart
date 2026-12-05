import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api_client.dart';
import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/data.dart';
import '../../state/auth.dart';
import '../design/components.dart';
import '../design/tokens.dart';
import '../widgets.dart';
import 'add_receipt.dart';
import '../../l10n/l10n.dart';

final _searchResults = FutureProvider.autoDispose.family<List<Receipt>, String>((ref, query) async {
  final household = await ref.watch(currentHouseholdProvider.future);
  try {
    return await ref.read(apiProvider).searchReceipts(household.id, query);
  } on ApiException catch (error) {
    if (error.statusCode != null || !ref.mounted) rethrow;
    final cached = ref.read(receiptsProvider).value;
    if (cached == null) rethrow;

    final term = query.replaceFirst(RegExp(r'^[#№]\s*'), '').toLowerCase();
    return cached.where((receipt) {
      final store = receipt.store;
      return receipt.id.toString() == term ||
          [
            store?.name,
            store?.chain,
            store?.address,
          ].whereType<String>().any((value) => value.toLowerCase().contains(term));
    }).toList();
  }
});

class ReceiptsScreen extends ConsumerStatefulWidget {
  const ReceiptsScreen({super.key});

  @override
  ConsumerState<ReceiptsScreen> createState() => _ReceiptsScreenState();
}

class _ReceiptsScreenState extends ConsumerState<ReceiptsScreen> {
  Timer? _poll;
  Timer? _searchDebounce;
  String _query = '';
  final _search = TextEditingController();
  bool _searchOpen = false;
  bool _needsAttention = false;

  bool _requiresAction(Receipt receipt) =>
      receipt.status == ReceiptStatus.failed || receipt.status == ReceiptStatus.needsReview;

  void _updateQuery(String input) {
    _searchDebounce?.cancel();
    final query = input.trim().replaceFirst(RegExp(r'^[#№]\s*'), '');
    if (query.isEmpty) {
      setState(() => _query = '');
      return;
    }
    _searchDebounce = Timer(const Duration(milliseconds: 250), () {
      setState(() => _query = query);
    });
  }

  @override
  void dispose() {
    _poll?.cancel();
    _searchDebounce?.cancel();
    _search.dispose();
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
    final feed = ref.watch(receiptsProvider);
    final searching = _query.isNotEmpty;
    final results = _searchResults(_query);
    final receipts = searching ? ref.watch(results) : feed;
    ref.listen(receiptsProvider, (_, next) => next.whenData(_schedulePoll));

    return Scaffold(
      appBar: AppBar(
        title: _searchOpen
            ? TextField(
                controller: _search,
                autofocus: true,
                textInputAction: TextInputAction.search,
                decoration: InputDecoration(hintText: tr('Магазин, адрес или № чека')),
                maxLength: 120,
                buildCounter: (_, {required currentLength, required isFocused, required maxLength}) => null,
                onChanged: _updateQuery,
              )
            : Text(tr('Чеки')),
        actions: [
          IconButton(
            tooltip: _searchOpen ? tr('Закрыть поиск') : tr('Найти чек'),
            icon: Icon(_searchOpen ? Icons.close : Icons.search),
            onPressed: () => setState(() {
              _searchOpen = !_searchOpen;
              if (!_searchOpen) {
                _searchDebounce?.cancel();
                _search.clear();
                _query = '';
              }
            }),
          ),
          const SizedBox(width: Gap.s),
        ],
      ),
      body: AsyncSwitcher(
        value: receipts,
        onRetry: () => searching ? ref.invalidate(results) : ref.invalidate(receiptsProvider),
        loading: const ListSkeleton(header: false, rows: 8),
        data: (list) {
          final visible = _needsAttention ? list.where(_requiresAction).toList() : list;
          final attention = (feed.value ?? list).where(_requiresAction).length;
          return Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 760),
              child: Column(
                children: [
                  if (attention > 0 || _needsAttention)
                    Align(
                      alignment: AlignmentDirectional.centerStart,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.s),
                        child: FilterChip(
                          label: Text(tr('Проверить · {0}', [attention])),
                          selected: _needsAttention,
                          onSelected: (selected) => setState(() => _needsAttention = selected),
                        ),
                      ),
                    ),
                  Expanded(
                    child: RefreshIndicator(
                      onRefresh: () async {
                        if (searching) {
                          ref.invalidate(results);
                          await ref.read(results.future);
                        } else {
                          ref.invalidate(receiptsProvider);
                          await ref.read(receiptsProvider.future);
                        }
                      },
                      child: list.isEmpty && !searching
                          ? const _EmptyReceipts()
                          : visible.isEmpty
                          ? ListView(
                              physics: const AlwaysScrollableScrollPhysics(),
                              children: [
                                EmptyView(
                                  icon: Icons.search_off,
                                  title: tr('Чеки не найдены'),
                                  subtitle: tr('Измените запрос или сбросьте фильтр'),
                                ),
                                Center(
                                  child: TextButton(
                                    onPressed: () => setState(() {
                                      _searchDebounce?.cancel();
                                      _search.clear();
                                      _query = '';
                                      _needsAttention = false;
                                    }),
                                    child: Text(tr('Сбросить поиск и фильтр')),
                                  ),
                                ),
                              ],
                            )
                          : ReceiptGroups(receipts: visible),
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class _EmptyReceipts extends ConsumerWidget {
  const _EmptyReceipts();

  @override
  Widget build(BuildContext context, WidgetRef ref) => ListView(
    physics: const AlwaysScrollableScrollPhysics(),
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

  bool _excludedFromTotal(ReceiptStatus status) => status == ReceiptStatus.failed || status == ReceiptStatus.processing;

  @override
  Widget build(BuildContext context) {
    final byDay = <DateTime, List<Receipt>>{};
    for (final receipt in receipts) {
      final date = receipt.date;
      final day = DateTime(date.year, date.month, date.day);
      (byDay[day] ??= []).add(receipt);
    }
    final groups = byDay.entries.toList()..sort((a, b) => b.key.compareTo(a.key));
    return ListView.builder(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(Gap.l, 0, Gap.l, Gap.xxl),
      itemCount: groups.length,
      itemBuilder: (context, i) {
        final MapEntry(key: day, value: items) = groups[i];
        final totals = <String, double>{};
        for (final receipt in items) {
          if (receipt.total == null || _excludedFromTotal(receipt.status)) continue;
          totals.update(receipt.currency, (sum) => sum + receipt.total!, ifAbsent: () => receipt.total!);
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(Gap.xs, Gap.l, Gap.xs, Gap.s),
              child: Row(
                children: [
                  Expanded(child: Text(dayTitle(day), style: Theme.of(context).textTheme.labelLarge)),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      for (final entry in totals.entries)
                        MoneyText(entry.value, entry.key, style: Theme.of(context).textTheme.labelLarge, round: false),
                    ],
                  ),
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
