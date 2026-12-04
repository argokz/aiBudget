import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api_client.dart';
import '../../core/location.dart';
import '../../models/models.dart';
import '../../state/auth.dart';
import '../../state/data.dart';
import '../widgets.dart';
import '../../l10n/l10n.dart';

/// Нижняя панель: снять чек, выбрать фото или отсканировать QR.
Future<void> showAddReceiptSheet(BuildContext context, WidgetRef ref) async {
  final household = await ref.read(currentHouseholdProvider.future);
  if (!context.mounted) return;
  if (!household.myRole.canAddReceipts) {
    showError(context, tr('У вашей роли нет прав добавлять чеки'));
    return;
  }
  final choice = await showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (context) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            leading: const Icon(Icons.photo_camera),
            title: Text(tr('Сфотографировать чек')),
            subtitle: Text(tr('Целиком, вместе с QR-кодом')),
            onTap: () => Navigator.pop(context, 'camera'),
          ),
          ListTile(
            leading: const Icon(Icons.photo_library),
            title: Text(tr('Выбрать фото')),
            onTap: () => Navigator.pop(context, 'gallery'),
          ),
          ListTile(
            leading: const Icon(Icons.qr_code_scanner),
            title: Text(tr('Сканировать QR-код')),
            subtitle: Text(tr('Быстрее и точнее, если QR читается')),
            onTap: () => Navigator.pop(context, 'qr'),
          ),
        ],
      ),
    ),
  );
  if (choice == null || !context.mounted) return;

  if (choice == 'qr') {
    final qr = await context.push<String>('/scan');
    if (qr == null || !context.mounted) return;
    await _submit(context, ref, household, (api, lat, lon) => api.submitQr(household.id, qr, lat: lat, lon: lon));
    return;
  }

  final file = await ImagePicker().pickImage(
    source: choice == 'camera' ? ImageSource.camera : ImageSource.gallery,
    // Claude всё равно уменьшает фото до ~1568 px по длинной стороне — больше не нужно грузить по слабой сети.
    maxWidth: 1600,
    maxHeight: 1600,
    imageQuality: 82,
  );
  if (file == null || !context.mounted) return;
  final bytes = await file.readAsBytes();
  if (!context.mounted) return;
  await _submit(
    context,
    ref,
    household,
    (api, lat, lon) => api.uploadReceipt(household.id, bytes, file.name, lat: lat, lon: lon),
  );
}

Future<void> _submit(
  BuildContext context,
  WidgetRef ref,
  Household household,
  Future<Receipt> Function(ApiClient api, double? lat, double? lon) send,
) async {
  final messenger = ScaffoldMessenger.of(context);
  messenger.showSnackBar(SnackBar(content: Text(tr('Отправляю чек…')), duration: Duration(seconds: 30)));
  try {
    final loc = await currentLocation();
    final receipt = await send(ref.read(apiProvider), loc?.$1, loc?.$2);
    messenger.hideCurrentSnackBar();
    invalidateReceiptData(ref);
    if (context.mounted) context.go('/receipts/${receipt.id}');
  } catch (e) {
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(SnackBar(content: Text(e.toString())));
  }
}
