import 'package:intl/intl.dart';

const _signs = {'KZT': '₸', 'RUB': '₽', 'UZS': 'сум', 'KGS': 'сом', 'USD': r'$', 'EUR': '€'};

String money(double? amount, String currency, {bool round = false}) {
  if (amount == null) return '—';
  if (round) amount = amount.roundToDouble();
  final digits = amount == amount.roundToDouble() ? 0 : 2;
  final value = NumberFormat.decimalPatternDigits(locale: 'ru', decimalDigits: digits).format(amount);
  return '$value ${_signs[currency] ?? currency}';
}

String qty(double value) =>
    value == value.roundToDouble() ? value.toStringAsFixed(0) : value.toStringAsFixed(3).replaceFirst(RegExp(r'0+$'), '');

String dateTime(DateTime d) => DateFormat('d MMM, HH:mm', 'ru').format(d);
String dayTitle(DateTime d) => DateFormat('d MMMM y', 'ru').format(d);

const _monthsIn = ['январе', 'феврале', 'марте', 'апреле', 'мае', 'июне', 'июле', 'августе', 'сентябре', 'октябре',
  'ноябре', 'декабре'];

/// «в декабре»
String monthIn(DateTime d) => 'в ${_monthsIn[d.month - 1]}';
