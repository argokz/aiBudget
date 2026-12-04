import 'package:aibudget/core/api_client.dart';
import 'package:aibudget/core/cache.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('ключ кэша не зависит от порядка параметров и пропускает null', () {
    expect(ResponseCache.key('/x', {'b': 2, 'a': 1, 'c': null}), '/x?a=1&b=2');
    expect(ResponseCache.key('/x', null), '/x');
  });

  test('холодный старт: сначала сохранённое, потом свежее; дальше — только сеть', () async {
    final cache = await ResponseCache.open();
    cache.write(ApiClient.cacheKey('/households/1/receipts', null), [1, 2]);

    // «новая сессия»: те же данные на диске, но в памяти их ещё нет
    final session = await ResponseCache.open();
    final api = ApiClient('http://fake', cache: session);
    final values = await api.swr<List<int>>('/households/1/receipts', () async => [1, 2, 3], (j) => List<int>.from(j as List)).toList();
    expect(values, [
      [1, 2],
      [1, 2, 3],
    ]);

    session.write(ApiClient.cacheKey('/households/1/receipts', null), [1, 2, 3]); // так делает перехватчик Dio при ответе сервера
    final again = await api.swr<List<int>>('/households/1/receipts', () async => [4], (j) => List<int>.from(j as List)).toList();
    expect(again, [
      [4],
    ]);
  });

  test('нет сети: показываем сохранённое вместо ошибки; ошибка сервера — пробрасываем', () async {
    final cache = await ResponseCache.open();
    cache.write(ApiClient.cacheKey('/goals', null), ['old']);
    final api = ApiClient('http://fake', cache: cache);

    final offline = await api
        .swr<List<String>>('/goals', () async => throw ApiException('Нет связи'), (j) => List<String>.from(j as List))
        .toList();
    expect(offline, [
      ['old'],
    ]);

    expect(
      api.swr<List<String>>('/goals', () async => throw ApiException('Нет доступа', statusCode: 403),
          (j) => List<String>.from(j as List)).toList(),
      throwsA(isA<ApiException>()),
    );
  });

  test('выход из аккаунта очищает кэш', () async {
    final cache = await ResponseCache.open();
    cache.write('/households', ['семья']);
    await cache.clear();
    expect(cache.read('/households'), isNull);
    expect((await ResponseCache.open()).read('/households'), isNull);
  });
}
