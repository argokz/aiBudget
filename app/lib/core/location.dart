import 'package:geolocator/geolocator.dart';

/// Текущая геолокация для привязки чека к магазину. Не блокирует загрузку: при отказе — null.
Future<(double, double)?> currentLocation() async {
  try {
    if (!await Geolocator.isLocationServiceEnabled()) return null;
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
      return null;
    }
    final pos = await Geolocator.getCurrentPosition(
      locationSettings: const LocationSettings(accuracy: LocationAccuracy.medium, timeLimit: Duration(seconds: 6)),
    );
    return (pos.latitude, pos.longitude);
  } catch (_) {
    return null;
  }
}
