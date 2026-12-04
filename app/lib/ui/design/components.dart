import 'dart:math' as math;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../state/net.dart';
import '../widgets.dart';
import 'tokens.dart';
import '../../l10n/l10n.dart';

/// Сумма денег: цифры одинаковой ширины, чтобы столбцы не «прыгали».
class MoneyText extends StatelessWidget {
  const MoneyText(this.amount, this.currency, {super.key, this.style, this.round = true, this.color});
  final double? amount;
  final String currency;
  final TextStyle? style;
  final bool round;
  final Color? color;

  @override
  Widget build(BuildContext context) => Text(
    money(amount, currency, round: round),
    style: (style ?? DefaultTextStyle.of(context).style).copyWith(
      fontFeatures: const [FontFeature.tabularFigures()],
      color: color,
    ),
    maxLines: 1,
    overflow: TextOverflow.fade,
    softWrap: false,
  );
}

/// Карточка с единым радиусом и откликом на нажатие.
class AppCard extends StatelessWidget {
  const AppCard({super.key, required this.child, this.onTap, this.padding = const EdgeInsets.all(Gap.l), this.color});
  final Widget child;
  final VoidCallback? onTap;
  final EdgeInsetsGeometry padding;
  final Color? color;

  @override
  Widget build(BuildContext context) => Card(
    color: color,
    child: InkWell(
      onTap: onTap,
      child: Padding(padding: padding, child: child),
    ),
  );
}

class SectionHeader extends StatelessWidget {
  const SectionHeader(this.title, {super.key, this.action, this.onAction, this.padding});
  final String title;
  final String? action;
  final VoidCallback? onAction;
  final EdgeInsetsGeometry? padding;

  @override
  Widget build(BuildContext context) => Padding(
    padding: padding ?? const EdgeInsets.fromLTRB(Gap.xs, Gap.xl, Gap.xs, Gap.s),
    child: Row(
      children: [
        Expanded(child: Text(title, style: Theme.of(context).textTheme.titleMedium)),
        if (action != null)
          TextButton(
            onPressed: onAction,
            style: TextButton.styleFrom(visualDensity: VisualDensity.compact),
            child: Text(action!),
          ),
      ],
    ),
  );
}

/// Полоса прогресса, которая плавно «доезжает» до значения.
class AnimatedBar extends StatelessWidget {
  const AnimatedBar({super.key, required this.value, this.color, this.height = 8, this.background});
  final double value;
  final Color? color;
  final double height;
  final Color? background;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final target = value.clamp(0.0, 1.0);
    return ClipRRect(
      borderRadius: BorderRadius.circular(height),
      child: SizedBox(
        height: height,
        child: TweenAnimationBuilder<double>(
          tween: Tween(begin: 0, end: target),
          duration: Motion.of(context, Motion.slow),
          curve: Motion.curve,
          builder: (context, v, _) => CustomPaint(
            painter: _BarPainter(v, color ?? scheme.primary, background ?? scheme.surfaceContainerHighest),
          ),
        ),
      ),
    );
  }
}

class _BarPainter extends CustomPainter {
  _BarPainter(this.value, this.color, this.background);
  final double value;
  final Color color;
  final Color background;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(Offset.zero & size, Paint()..color = background);
    canvas.drawRect(Rect.fromLTWH(0, 0, size.width * value, size.height), Paint()..color = color);
  }

  @override
  bool shouldRepaint(_BarPainter old) => old.value != value || old.color != color || old.background != background;
}

/// Кольцо прогресса (калории, лимит) с плавной анимацией.
class AnimatedRing extends StatelessWidget {
  const AnimatedRing({
    super.key,
    required this.value,
    required this.child,
    this.size = 120,
    this.stroke = 10,
    this.color,
  });
  final double value;
  final Widget child;
  final double size;
  final double stroke;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return SizedBox.square(
      dimension: size,
      child: TweenAnimationBuilder<double>(
        tween: Tween(begin: 0, end: value.clamp(0.0, 1.0)),
        duration: Motion.of(context, Motion.slow),
        curve: Motion.curve,
        builder: (context, v, child) => CustomPaint(
          painter: _RingPainter(v, color ?? scheme.primary, scheme.surfaceContainerHighest, stroke),
          child: Center(child: child),
        ),
        child: child,
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  _RingPainter(this.value, this.color, this.background, this.stroke);
  final double value;
  final Color color;
  final Color background;
  final double stroke;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = (Offset.zero & size).deflate(stroke / 2);
    final base = Paint()
      ..color = background
      ..style = PaintingStyle.stroke
      ..strokeWidth = stroke;
    canvas.drawArc(rect, 0, math.pi * 2, false, base);
    if (value > 0) {
      canvas.drawArc(
        rect,
        -math.pi / 2,
        math.pi * 2 * value,
        false,
        Paint()
          ..color = color
          ..style = PaintingStyle.stroke
          ..strokeCap = StrokeCap.round
          ..strokeWidth = stroke,
      );
    }
  }

  @override
  bool shouldRepaint(_RingPainter old) => old.value != value || old.color != color;
}

// ---------------- Загрузка без «крутилок» ----------------

/// Серые плашки на месте будущего контента. Один общий «пульс» на весь блок — дёшево для слабых устройств.
class Skeleton extends StatefulWidget {
  const Skeleton({super.key, required this.child});
  final Widget child;

  @override
  State<Skeleton> createState() => _SkeletonState();
}

class _SkeletonState extends State<Skeleton> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 900));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (Motion.reduced(context)) {
      _c.value = 1;
    } else if (!_c.isAnimating) {
      _c.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => FadeTransition(
    opacity: Tween(begin: 0.45, end: 1.0).animate(_c),
    child: ExcludeSemantics(child: widget.child),
  );
}

class Bone extends StatelessWidget {
  const Bone({super.key, this.width, this.height = 14, this.radius = 8});
  final double? width;
  final double height;
  final double radius;

  @override
  Widget build(BuildContext context) => Container(
    width: width,
    height: height,
    decoration: BoxDecoration(
      color: Theme.of(context).colorScheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(radius),
    ),
  );
}

/// Типовой скелетон списка: карточка-заголовок + строки.
class ListSkeleton extends StatelessWidget {
  const ListSkeleton({super.key, this.rows = 6, this.header = true});
  final int rows;
  final bool header;

  @override
  Widget build(BuildContext context) => Skeleton(
    child: ListView(
      physics: const NeverScrollableScrollPhysics(),
      padding: const EdgeInsets.all(Gap.l),
      children: [
        if (header) ...[const Bone(height: 120, radius: Radii.l), const SizedBox(height: Gap.xl)],
        for (var i = 0; i < rows; i++)
          Padding(
            padding: const EdgeInsets.only(bottom: Gap.l),
            child: Row(
              children: [
                const Bone(width: 40, height: 40, radius: 13),
                const SizedBox(width: Gap.m),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Bone(width: 120.0 + (i % 3) * 40),
                      const SizedBox(height: 6),
                      const Bone(width: 80, height: 10),
                    ],
                  ),
                ),
                const Bone(width: 60),
              ],
            ),
          ),
      ],
    ),
  );
}

/// Смена «загрузка → данные / ошибка» мягким растворением.
/// При обновлении показывает прежние данные, а не скелетон.
class AsyncSwitcher<T> extends StatelessWidget {
  const AsyncSwitcher({super.key, required this.value, required this.data, this.loading, this.onRetry});
  final AsyncValue<T> value;
  final Widget Function(T data) data;
  final Widget? loading;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final Widget child;
    if (value.hasValue) {
      child = KeyedSubtree(key: const ValueKey('data'), child: data(value.requireValue));
    } else if (value.hasError) {
      child = KeyedSubtree(
        key: const ValueKey('error'),
        child: ErrorView(value.error!, onRetry: onRetry),
      );
    } else {
      child = KeyedSubtree(key: const ValueKey('loading'), child: loading ?? const ListSkeleton());
    }
    return AnimatedSwitcher(duration: Motion.of(context, Motion.normal), switchInCurve: Motion.curve, child: child);
  }
}

/// Тонкая плашка «нет сети — показаны сохранённые данные».
class OfflineBanner extends ConsumerWidget {
  const OfflineBanner({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final offline = ref.watch(offlineProvider);
    final scheme = Theme.of(context).colorScheme;
    return AnimatedSize(
      duration: Motion.of(context, Motion.normal),
      curve: Motion.curve,
      child: offline
          ? Material(
              color: scheme.inverseSurface,
              child: SafeArea(
                bottom: false,
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: Gap.l, vertical: 6),
                  child: Row(
                    children: [
                      Icon(Icons.cloud_off, size: 16, color: scheme.onInverseSurface),
                      const SizedBox(width: Gap.s),
                      Expanded(
                        child: Text(
                          tr('Нет сети — показаны сохранённые данные'),
                          style: TextStyle(color: scheme.onInverseSurface, fontSize: 13),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            )
          : const SizedBox(width: double.infinity),
    );
  }
}
