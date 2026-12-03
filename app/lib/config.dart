import 'package:flutter/foundation.dart';

/// Адрес бэкенда. Переопределяется при сборке: `--dart-define=API_URL=https://api.example.kz`.
String get apiBaseUrl {
  const fromEnv = String.fromEnvironment('API_URL');
  if (fromEnv.isNotEmpty) return fromEnv;
  // Эмулятор Android видит компьютер разработчика по адресу 10.0.2.2.
  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    return 'http://10.0.2.2:8000';
  }
  return 'http://localhost:8000';
}
