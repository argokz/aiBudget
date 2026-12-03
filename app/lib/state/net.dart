import 'package:flutter_riverpod/flutter_riverpod.dart';

/// true — последний запрос не дошёл до сервера (нет сети): экраны показывают сохранённые данные.
final offlineProvider = NotifierProvider<OfflineNotifier, bool>(OfflineNotifier.new);

class OfflineNotifier extends Notifier<bool> {
  @override
  bool build() => false;

  void set(bool offline) {
    if (state != offline) state = offline;
  }
}
