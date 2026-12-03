import 'package:material_ui/material_ui.dart';

/// Отступы — сетка 4 pt.
abstract final class Gap {
  static const xs = 4.0;
  static const s = 8.0;
  static const m = 12.0;
  static const l = 16.0;
  static const xl = 24.0;
  static const xxl = 32.0;

  /// Горизонтальные поля экрана.
  static const screen = EdgeInsets.symmetric(horizontal: l);
}

abstract final class Radii {
  static const s = 12.0;
  static const m = 16.0;
  static const l = 22.0;
  static const card = BorderRadius.all(Radius.circular(l));
}

/// Движение: короткие анимации, которые не тормозят на слабых телефонах.
abstract final class Motion {
  static const fast = Duration(milliseconds: 150);
  static const normal = Duration(milliseconds: 220);
  static const slow = Duration(milliseconds: 420);
  static const curve = Curves.easeOutCubic;

  /// В системе включено «уменьшить движение» — анимации выключаем.
  static bool reduced(BuildContext context) => MediaQuery.maybeDisableAnimationsOf(context) ?? false;

  static Duration of(BuildContext context, Duration d) => reduced(context) ? Duration.zero : d;
}
