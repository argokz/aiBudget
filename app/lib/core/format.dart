import 'package:intl/intl.dart';

import '../l10n/l10n.dart';

const _signs = {'KZT': '₸', 'RUB': '₽', 'UZS': 'сум', 'KGS': 'сом', 'USD': r'$', 'EUR': '€'};

/// Суммы везде в одном формате (пробел между тысячами) — независимо от языка интерфейса.
String money(double? amount, String currency, {bool round = false}) {
  if (amount == null) return '—';
  if (round) amount = amount.roundToDouble();
  final digits = amount == amount.roundToDouble() ? 0 : 2;
  final value = NumberFormat.decimalPatternDigits(locale: 'ru', decimalDigits: digits).format(amount);
  return '$value ${_signs[currency] ?? currency}';
}

String qty(double value) => value == value.roundToDouble()
    ? value.toStringAsFixed(0)
    : value.toStringAsFixed(3).replaceFirst(RegExp(r'0+$'), '');

String dateTime(DateTime d) => DateFormat('d MMM, HH:mm', localeCode).format(d);
String dayTitle(DateTime d) => DateFormat('d MMMM y', localeCode).format(d);

// Ключи переводов — целые фразы: по-казахски «в марте» — одно слово («наурызда»).
const _monthsIn = [
  'в январе',
  'в феврале',
  'в марте',
  'в апреле',
  'в мае',
  'в июне',
  'в июле',
  'в августе',
  'в сентябре',
  'в октябре',
  'в ноябре',
  'в декабре',
];

/// «в декабре» / «желтоқсанда» / «in December»
String monthIn(DateTime d) => tr(_monthsIn[d.month - 1]);

/// «в марте 2027» / «2027 ж. наурызда» / «in March 2027»
String monthYearIn(DateTime d) =>
    currentLang == AppLang.kk ? '${d.year} ж. ${monthIn(d)}' : '${monthIn(d)} ${d.year}';

String capitalize(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);
