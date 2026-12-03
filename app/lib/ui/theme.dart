import 'package:material_ui/material_ui.dart';

const _seed = Color(0xFF0E7C66); // спокойный зелёный — «деньги и здоровье»

ThemeData buildTheme(Brightness brightness) {
  final scheme = ColorScheme.fromSeed(seedColor: _seed, brightness: brightness);
  return ThemeData(
    colorScheme: scheme,
    useMaterial3: true,
    inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
    cardTheme: CardThemeData(
      elevation: 0,
      color: scheme.surfaceContainerLow,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      margin: EdgeInsets.zero,
    ),
  );
}

/// Палитра для диаграмм категорий (различима в светлой и тёмной теме).
const chartColors = [
  Color(0xFF0E7C66),
  Color(0xFFE07A2E),
  Color(0xFF3A6FD8),
  Color(0xFFC2417A),
  Color(0xFF8A63D2),
  Color(0xFF2F9E9E),
  Color(0xFFB59B1E),
  Color(0xFF7A7A7A),
];
