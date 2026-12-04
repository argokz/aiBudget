import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../../state/lang.dart';
import '../money/dialogs.dart';
import '../widgets.dart';
import '../design/components.dart';
import '../../l10n/l10n.dart';

class FamilyScreen extends ConsumerWidget {
  const FamilyScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final households = ref.watch(householdsProvider);
    final current = ref.watch(currentHouseholdProvider).value;
    final me = ref.watch(authProvider).value;

    return Scaffold(
      appBar: AppBar(
        title: Text(tr('Семья')),
        actions: [
          IconButton(
            tooltip: tr('Выйти'),
            icon: const Icon(Icons.logout),
            onPressed: () => ref.read(authProvider.notifier).logout(),
          ),
        ],
      ),
      body: households.when(
        skipLoadingOnRefresh: true,
        loading: () => const ListSkeleton(header: false),
        error: (e, _) => ErrorView(e, onRetry: () => ref.invalidate(householdsProvider)),
        data: (list) => RefreshIndicator(
          onRefresh: () => ref.refresh(householdsProvider.future),
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (me != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: Text(tr('Вы вошли как {0}', [me.name.isEmpty ? me.email ?? '' : me.name])),
                ),
              const _LanguagePicker(),
              const SizedBox(height: 16),
              if (current != null) _HouseholdCard(household: current, myUserId: me?.id),
              const SizedBox(height: 16),
              if (list.length > 1) ...[
                Text(tr('Другие бюджеты'), style: Theme.of(context).textTheme.titleMedium),
                for (final h in list.where((h) => h.id != current?.id))
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.swap_horiz),
                    title: Text(h.name),
                    subtitle: Text(tr('{0} чел. · {1}', [h.members.length, h.myRole.title])),
                    onTap: () {
                      ref.read(selectedHouseholdProvider.notifier).select(h.id);
                      invalidateReceiptData(ref);
                    },
                  ),
                const SizedBox(height: 8),
              ],
              OutlinedButton.icon(
                icon: const Icon(Icons.group_add),
                label: Text(tr('Присоединиться по коду приглашения')),
                onPressed: () => _join(context, ref),
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                icon: const Icon(Icons.add_home),
                label: Text(tr('Создать отдельный бюджет')),
                onPressed: () => _create(context, ref),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _join(BuildContext context, WidgetRef ref) async {
    final code = await askText(context, tr('Код приглашения'), tr('Вставьте код или ссылку из приглашения'));
    if (code == null) return;
    final clean = code.contains('join_') ? code.split('join_').last : code;
    try {
      final h = await ref.read(apiProvider).joinHousehold(clean);
      ref.invalidate(householdsProvider);
      ref.read(selectedHouseholdProvider.notifier).select(h.id);
      invalidateReceiptData(ref);
      if (context.mounted) showError(context, tr('Вы присоединились к «{0}»', [h.name]));
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  Future<void> _create(BuildContext context, WidgetRef ref) async {
    final name = await askText(context, tr('Новый бюджет'), tr('Например: «Дача» или «Родители»'));
    if (name == null) return;
    try {
      final h = await ref.read(apiProvider).createHousehold(name);
      ref.invalidate(householdsProvider);
      ref.read(selectedHouseholdProvider.notifier).select(h.id);
      invalidateReceiptData(ref);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}

class _HouseholdCard extends ConsumerWidget {
  const _HouseholdCard({required this.household, this.myUserId});
  final Household household;
  final int? myUserId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final text = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(household.name, style: text.titleLarge),
            Text(
              tr('Валюта: {0} · ваша роль: {1}', [household.currency, household.myRole.title]),
              style: text.bodySmall,
            ),
            const SizedBox(height: 8),
            for (final m in household.members)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: CircleAvatar(child: Text(m.name.isEmpty ? '?' : m.name.characters.first.toUpperCase())),
                title: Text(
                  m.userId == myUserId ? tr('{0} (вы)', [m.name]) : (m.name.isEmpty ? tr('Без имени') : m.name),
                ),
                subtitle: Text(m.role.title),
                trailing: household.myRole.canManage && m.userId != myUserId && m.role != Role.owner
                    ? PopupMenuButton<String>(
                        onSelected: (action) => _memberAction(context, ref, m, action),
                        itemBuilder: (_) => [
                          for (final r in [Role.admin, Role.member, Role.child])
                            if (r != m.role) PopupMenuItem(value: r.name, child: Text(tr('Сделать: {0}', [r.title]))),
                          PopupMenuItem(value: 'remove', child: Text(tr('Исключить'))),
                        ],
                      )
                    : null,
              ),
            if (household.myRole.canManage) ...[
              const SizedBox(height: 8),
              FilledButton.icon(
                icon: const Icon(Icons.person_add),
                label: Text(tr('Пригласить члена семьи')),
                onPressed: () => _invite(context, ref),
              ),
            ],
            if (household.myRole != Role.owner && myUserId != null)
              TextButton(
                onPressed: () => _memberAction(context, ref, null, 'leave'),
                child: Text(tr('Покинуть этот бюджет')),
              ),
          ],
        ),
      ),
    );
  }

  Future<void> _memberAction(BuildContext context, WidgetRef ref, Member? m, String action) async {
    final api = ref.read(apiProvider);
    try {
      if (action == 'leave') {
        await api.removeMember(household.id, myUserId!);
        ref.read(selectedHouseholdProvider.notifier).select(-1);
      } else if (action == 'remove') {
        await api.removeMember(household.id, m!.userId);
      } else {
        await api.changeRole(household.id, m!.userId, Role.values.byName(action));
      }
      ref.invalidate(householdsProvider);
      invalidateReceiptData(ref);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  Future<void> _invite(BuildContext context, WidgetRef ref) async {
    final role = await showDialog<Role>(
      context: context,
      builder: (context) => SimpleDialog(
        title: Text(tr('Кого приглашаем?')),
        children: [
          for (final r in [Role.member, Role.admin, Role.child])
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, r),
              child: ListTile(
                title: Text(r.title),
                subtitle: Text(switch (r) {
                  Role.admin => tr('Может приглашать и управлять семьёй'),
                  Role.member => tr('Добавляет свои чеки, видит общий бюджет'),
                  Role.child => tr('Только просмотр'),
                  Role.owner => '',
                }),
              ),
            ),
        ],
      ),
    );
    if (role == null || !context.mounted) return;
    try {
      final invite = await ref.read(apiProvider).createInvite(household.id, role);
      if (!context.mounted) return;
      final share = invite.telegramLink ?? invite.code;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(tr('Приглашение')),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                invite.telegramLink != null
                    ? tr(
                        'Отправьте ссылку члену семьи — она откроет нашего Telegram-бота. Или продиктуйте код: «Семья» → «Присоединиться по коду приглашения».',
                      )
                    : tr('Передайте код члену семьи: в приложении «Семья» → «Присоединиться по коду приглашения».'),
              ),
              const SizedBox(height: 12),
              SelectableText(share, style: Theme.of(context).textTheme.titleMedium),
              if (invite.telegramLink != null) SelectableText(tr('Код: {0}', [invite.code])),
              const SizedBox(height: 8),
              Text(tr('Действует до {0}', [dateTime(invite.expiresAt)]), style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () {
                Clipboard.setData(ClipboardData(text: share));
                Navigator.pop(context);
              },
              child: Text(tr('Скопировать')),
            ),
          ],
        ),
      );
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }
}


/// Язык интерфейса: применяется сразу и сохраняется в профиль (его же использует Telegram-бот).
class _LanguagePicker extends ConsumerWidget {
  const _LanguagePicker();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final lang = ref.watch(langProvider);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(tr('Язык'), style: Theme.of(context).textTheme.titleMedium),
      const SizedBox(height: 8),
      SegmentedButton<AppLang>(
        showSelectedIcon: false,
        segments: [for (final l in AppLang.values) ButtonSegment(value: l, label: Text(l.title))],
        selected: {lang},
        onSelectionChanged: (s) => ref.read(langProvider.notifier).set(s.first),
      ),
    ]);
  }
}
