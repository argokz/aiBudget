import 'package:material_ui/material_ui.dart';

/// Иконка и цвет категории — одни и те же во всём приложении.
class CategoryLook {
  const CategoryLook(this.icon, this.color);
  final IconData icon;
  final Color color;
}

const _looks = <String, CategoryLook>{
  'food': CategoryLook(Icons.shopping_basket_outlined, Color(0xFF2E9E5B)),
  'food.dairy': CategoryLook(Icons.egg_outlined, Color(0xFF3A8FD8)),
  'food.meat': CategoryLook(Icons.set_meal_outlined, Color(0xFFC2414B)),
  'food.fish': CategoryLook(Icons.set_meal_outlined, Color(0xFF2F7E9E)),
  'food.vegetables': CategoryLook(Icons.eco_outlined, Color(0xFF3E9E3A)),
  'food.fruits': CategoryLook(Icons.apple, Color(0xFFE0663A)),
  'food.bakery': CategoryLook(Icons.bakery_dining_outlined, Color(0xFFB5832A)),
  'food.grains': CategoryLook(Icons.rice_bowl_outlined, Color(0xFFA88A3B)),
  'food.canned': CategoryLook(Icons.inventory_2_outlined, Color(0xFF8A6D4E)),
  'food.oil_spices': CategoryLook(Icons.water_drop_outlined, Color(0xFFC9A227)),
  'food.frozen': CategoryLook(Icons.ac_unit, Color(0xFF4AA3C9)),
  'food.ready': CategoryLook(Icons.takeout_dining_outlined, Color(0xFFE07A2E)),
  'food.sweets': CategoryLook(Icons.cake_outlined, Color(0xFFC2417A)),
  'food.snacks': CategoryLook(Icons.cookie_outlined, Color(0xFFD08A2E)),
  'food.drinks': CategoryLook(Icons.local_drink_outlined, Color(0xFF3A6FD8)),
  'food.tea_coffee': CategoryLook(Icons.coffee_outlined, Color(0xFF7B5A43)),
  'food.baby': CategoryLook(Icons.child_care_outlined, Color(0xFF8A63D2)),
  'alcohol': CategoryLook(Icons.wine_bar_outlined, Color(0xFF8E3A59)),
  'tobacco': CategoryLook(Icons.smoking_rooms_outlined, Color(0xFF6B6B6B)),
  'cafe': CategoryLook(Icons.restaurant_outlined, Color(0xFFE0663A)),
  'household': CategoryLook(Icons.cleaning_services_outlined, Color(0xFF2F9E9E)),
  'hygiene': CategoryLook(Icons.spa_outlined, Color(0xFF8A63D2)),
  'pharmacy': CategoryLook(Icons.medication_outlined, Color(0xFFD84A4A)),
  'kids': CategoryLook(Icons.toys_outlined, Color(0xFFE0A100)),
  'pets': CategoryLook(Icons.pets_outlined, Color(0xFF9E6B3A)),
  'clothes': CategoryLook(Icons.checkroom_outlined, Color(0xFF5A6FD8)),
  'electronics': CategoryLook(Icons.devices_outlined, Color(0xFF4A5A6B)),
  'home': CategoryLook(Icons.home_repair_service_outlined, Color(0xFF7A6B3A)),
  'transport': CategoryLook(Icons.directions_car_outlined, Color(0xFF3A6FD8)),
  'utilities': CategoryLook(Icons.wifi, Color(0xFF2F7E9E)),
  'entertainment': CategoryLook(Icons.celebration_outlined, Color(0xFFC2417A)),
  'education': CategoryLook(Icons.menu_book_outlined, Color(0xFF3A8F6F)),
  'gifts': CategoryLook(Icons.card_giftcard, Color(0xFFD84A7A)),
  'other': CategoryLook(Icons.category_outlined, Color(0xFF7A7A7A)),
};

CategoryLook lookFor(String? slug) {
  if (slug == null) return _looks['other']!;
  return _looks[slug] ?? _looks[slug.split('.').first] ?? _looks['other']!;
}

class CategoryAvatar extends StatelessWidget {
  const CategoryAvatar(this.slug, {super.key, this.size = 40});
  final String? slug;
  final double size;

  @override
  Widget build(BuildContext context) {
    final look = lookFor(slug);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: look.color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(size * 0.32),
      ),
      child: Icon(look.icon, size: size * 0.52, color: look.color),
    );
  }
}
