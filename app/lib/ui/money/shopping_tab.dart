import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

/// Общий список покупок семьи. Чек сам вычёркивает купленное,
/// а всё, чего в списке не было, попадает в «незапланированное».
class ShoppingTab extends ConsumerStatefulWidget {
  const ShoppingTab({super.key});

  @override
  ConsumerState<ShoppingTab> createState() => _ShoppingTabState();
}

class _ShoppingTabState extends ConsumerState<ShoppingTab> {
  final _input = TextEditingController();
  final _focus = FocusNode();
  bool _busy = false;

  @override
  void dispose() {
    _input.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<int> _householdId() async => (await ref.read(currentHouseholdProvider.future)).id;

  Future<void> _run(Future<void> Function(int householdId) action) async {
    try {
      await action(await _householdId());
      ref.invalidate(shoppingListProvider);
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  Future<void> _add() async {
    final text = _input.text.trim();
    if (text.isEmpty || _busy) return;
    setState(() => _busy = true);
    await _run((hid) async {
      await ref.read(apiProvider).addShopping(hid, text);
      _input.clear();
    });
    if (mounted) {
      setState(() => _busy = false);
      _focus.requestFocus();
    }
  }

  @override
  Widget build(BuildContext context) {
    final list = ref.watch(shoppingListProvider);
    final text = Theme.of(context).textTheme;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _input,
                  focusNode: _focus,
                  decoration: InputDecoration(
                    hintText: tr('Что купить? Можно через запятую'),
                    prefixIcon: Icon(Icons.add_shopping_cart),
                    isDense: true,
                  ),
                  textInputAction: TextInputAction.done,
                  onSubmitted: (_) => _add(),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(onPressed: _busy ? null : _add, icon: const Icon(Icons.add), tooltip: tr('Добавить')),
            ],
          ),
        ),
        Expanded(
          child: list.when(
            skipLoadingOnRefresh: true,
            loading: () => const ListSkeleton(header: false),
            error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(shoppingListProvider)),
            data: (items) {
              final open = items.where((i) => !i.checked).toList();
              final done = items.where((i) => i.checked).toList();
              return RefreshIndicator(
                onRefresh: () => ref.refresh(shoppingListProvider.future),
                child: ListView(
                  padding: const EdgeInsets.only(bottom: 32),
                  children: [
                    if (items.isEmpty)
                      EmptyView(
                        icon: Icons.checklist,
                        title: tr('Список покупок пуст'),
                        subtitle: tr(
                          'Запишите, что нужно купить, — и вся семья увидит список. Пришлёте чек — купленное вычеркнется само, а остальное попадёт в «незапланированное».',
                        ),
                      ),
                    for (final item in open) _tile(item),
                    if (done.isNotEmpty) ...[
                      Padding(
                        padding: const EdgeInsets.fromLTRB(16, 16, 8, 0),
                        child: Row(
                          children: [
                            Expanded(child: Text(tr('Куплено'), style: text.titleSmall)),
                            TextButton(
                              onPressed: () => _run((hid) => ref.read(apiProvider).clearCheckedShopping(hid)),
                              child: Text(tr('Убрать')),
                            ),
                          ],
                        ),
                      ),
                      for (final item in done) _tile(item),
                    ],
                  ],
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _tile(ShoppingItem item) {
    final scheme = Theme.of(context).colorScheme;
    return Dismissible(
      key: ValueKey('shop-${item.id}'),
      direction: DismissDirection.endToStart,
      background: Container(
        color: scheme.errorContainer,
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: 24),
        child: const Icon(Icons.delete_outline),
      ),
      onDismissed: (_) => _run((hid) => ref.read(apiProvider).deleteShopping(hid, item.id)),
      child: CheckboxListTile(
        controlAffinity: ListTileControlAffinity.leading,
        value: item.checked,
        title: Text(
          item.title,
          style: item.checked
              ? TextStyle(decoration: TextDecoration.lineThrough, color: scheme.onSurfaceVariant)
              : null,
        ),
        subtitle: item.boughtInReceipt != null
            ? InkWell(
                onTap: () => context.go('/receipts/${item.boughtInReceipt}'),
                child: Text(tr('найдено в чеке №{0}', [item.boughtInReceipt])),
              )
            : item.priceHint != null && !item.checked
            ? Text(
                tr('Дешевле: {0}', [item.priceHint!.replaceFirst('дешевле ', '')]),
                style: TextStyle(color: scheme.primary),
              )
            : null,
        onChanged: (v) => _run((hid) => ref.read(apiProvider).checkShopping(hid, item.id, v ?? false)),
      ),
    );
  }
}
