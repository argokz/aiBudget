import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

double? parseAmount(String text) => double.tryParse(text.replaceAll(' ', '').replaceAll(' ', '').replaceAll(',', '.'));

class AmountField extends StatelessWidget {
  const AmountField({super.key, required this.controller, this.label = 'Сумма', this.currency = '₸', this.autofocus = false});
  final TextEditingController controller;
  final String label;
  final String currency;
  final bool autofocus;

  @override
  Widget build(BuildContext context) => TextFormField(
        controller: controller,
        autofocus: autofocus,
        decoration: InputDecoration(labelText: label, suffixText: currency),
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,\s]'))],
        validator: (v) {
          final value = parseAmount(v ?? '');
          return value == null || value <= 0 ? 'Введите сумму больше нуля' : null;
        },
      );
}

/// Простой диалог «введите сумму». Возвращает число или null.
Future<double?> askAmount(
  BuildContext context, {
  required String title,
  String? hint,
  String action = 'OK',
  String label = 'Сумма',
  String unit = '₸',
}) =>
    showDialog<double>(
      context: context,
      builder: (_) => _AmountDialog(title: title, hint: hint, action: action, label: label, unit: unit),
    );

class _AmountDialog extends StatefulWidget {
  const _AmountDialog({required this.title, this.hint, required this.action, required this.label, required this.unit});
  final String title;
  final String? hint;
  final String action;
  final String label;
  final String unit;

  @override
  State<_AmountDialog> createState() => _AmountDialogState();
}

class _AmountDialogState extends State<_AmountDialog> {
  // Контроллер живёт вместе с диалогом — иначе он уничтожается раньше, чем закончится анимация закрытия.
  final _controller = TextEditingController();
  final _form = GlobalKey<FormState>();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title),
        content: Form(
          key: _form,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (widget.hint != null) ...[Text(widget.hint!), const SizedBox(height: 12)],
            AmountField(controller: _controller, autofocus: true, label: widget.label, currency: widget.unit),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Отмена')),
          FilledButton(
            onPressed: () {
              if (_form.currentState!.validate()) Navigator.pop(context, parseAmount(_controller.text));
            },
            child: Text(widget.action),
          ),
        ],
      );
}

/// Диалог с одним текстовым полем. Возвращает непустую строку или null.
Future<String?> askText(BuildContext context, String title, String hint) =>
    showDialog<String>(context: context, builder: (_) => _TextDialog(title: title, hint: hint));

class _TextDialog extends StatefulWidget {
  const _TextDialog({required this.title, required this.hint});
  final String title;
  final String hint;

  @override
  State<_TextDialog> createState() => _TextDialogState();
}

class _TextDialogState extends State<_TextDialog> {
  final _controller = TextEditingController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title),
        content: TextField(controller: _controller, autofocus: true, decoration: InputDecoration(hintText: widget.hint)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Отмена')),
          FilledButton(
            onPressed: () {
              final v = _controller.text.trim();
              Navigator.pop(context, v.isEmpty ? null : v);
            },
            child: const Text('OK'),
          ),
        ],
      );
}

Future<bool> confirm(BuildContext context, String title, String text, {String action = 'Да'}) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(text),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(action)),
        ],
      ),
    ) ??
    false;
