"""Суточная норма калорий и БЖУ по формуле Миффлина — Сан-Жеора, с ограничениями безопасности.

Это ориентир, а не медицинская рекомендация: дефицит не больше 20% и не ниже минимума калорий,
худеть ниже нормального ИМТ не предлагаем, подросткам — только поддержание веса.
"""

import math
from dataclasses import dataclass, field
from datetime import date

from app.models import Activity, HealthProfile, Sex, WeightGoal

DISCLAIMER = (
    "Расчёт — ориентир по формуле Миффлина — Сан-Жеора, не медицинская рекомендация. "
    "При заболеваниях, беременности и для детей — посоветуйтесь с врачом."
)
ACTIVITY_FACTOR = {
    Activity.sedentary: 1.2,
    Activity.light: 1.375,
    Activity.moderate: 1.55,
    Activity.active: 1.725,
    Activity.very_active: 1.9,
}
KCAL_PER_KG = 7700
MAX_DEFICIT = 0.20
MAX_SURPLUS = 0.15
MAX_LOSE_PACE = 1.0
MAX_GAIN_PACE = 0.5
MIN_KCAL = {Sex.female: 1200, Sex.male: 1500}
PROTEIN_PER_KG = {WeightGoal.lose: 1.6, WeightGoal.maintain: 1.2, WeightGoal.gain: 1.8}
FAT_SHARE = 0.30
MIN_BMI = 18.5


@dataclass
class Targets:
    ready: bool
    missing: list[str] = field(default_factory=list)
    age: int | None = None
    weight_kg: float | None = None
    bmi: float | None = None
    bmi_category: str | None = None
    bmr: int | None = None
    tdee: int | None = None  # расход с учётом активности
    goal: WeightGoal = WeightGoal.maintain
    kcal: int | None = None
    protein_g: int | None = None
    fat_g: int | None = None
    carbs_g: int | None = None
    weeks_to_target: int | None = None
    warnings: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER


def bmi_category(bmi: float) -> str:
    if bmi < 18.5:
        return "дефицит массы"
    if bmi < 25:
        return "норма"
    if bmi < 30:
        return "избыточный вес"
    return "ожирение"


def compute_targets(profile: HealthProfile | None, weight_kg: float | None, today: date | None = None) -> Targets:
    today = today or date.today()
    missing = []
    if profile is None or profile.sex is None:
        missing.append("пол")
    if profile is None or not profile.birth_year:
        missing.append("год рождения")
    if profile is None or not profile.height_cm:
        missing.append("рост")
    if not weight_kg:
        missing.append("вес")
    if missing:
        return Targets(ready=False, missing=missing)

    age = today.year - profile.birth_year
    h = profile.height_cm
    w = weight_kg
    bmi = w / (h / 100) ** 2
    t = Targets(ready=True, age=age, weight_kg=w, bmi=round(bmi, 1), bmi_category=bmi_category(bmi))

    bmr = 10 * w + 6.25 * h - 5 * age + (5 if profile.sex == Sex.male else -161)
    tdee = bmr * ACTIVITY_FACTOR[profile.activity]
    t.bmr, t.tdee = round(bmr), round(tdee)

    goal = profile.goal
    if age < 18 and goal != WeightGoal.maintain:
        t.warnings.append("До 18 лет считаем только поддержание веса — цели по весу обсудите с педиатром.")
        goal = WeightGoal.maintain
    if goal == WeightGoal.lose and bmi < MIN_BMI + 0.5:
        t.warnings.append("Вес уже около нижней границы нормы — худеть не рекомендуем, считаем поддержание.")
        goal = WeightGoal.maintain
    if goal == WeightGoal.lose and profile.target_weight_kg and profile.target_weight_kg / (h / 100) ** 2 < MIN_BMI:
        safe = math.ceil(MIN_BMI * (h / 100) ** 2)
        t.warnings.append(f"Целевой вес ниже нормы по ИМТ. Безопасный минимум для вашего роста — около {safe} кг.")
    t.goal = goal

    kcal = tdee
    if goal == WeightGoal.lose:
        pace = min(profile.pace_kg_week, MAX_LOSE_PACE)
        deficit = min(pace * KCAL_PER_KG / 7, tdee * MAX_DEFICIT)
        kcal = tdee - deficit
        floor = MIN_KCAL[profile.sex]
        if kcal < floor:
            kcal = floor
            t.warnings.append(f"Не опускаемся ниже {floor} ккал в день — это небезопасно без врача.")
    elif goal == WeightGoal.gain:
        pace = min(profile.pace_kg_week, MAX_GAIN_PACE)
        kcal = tdee + min(pace * KCAL_PER_KG / 7, tdee * MAX_SURPLUS)

    # реальный темп, который даёт выбранная норма, — по нему считаем срок до цели
    real_pace = abs(tdee - kcal) * 7 / KCAL_PER_KG
    if goal != WeightGoal.maintain and real_pace < profile.pace_kg_week - 0.01:
        t.warnings.append(f"Темп снижен до безопасного: около {real_pace:.1f} кг в неделю.")
    if profile.target_weight_kg and goal != WeightGoal.maintain and real_pace > 0:
        diff = profile.target_weight_kg - w
        if (goal == WeightGoal.lose and diff < 0) or (goal == WeightGoal.gain and diff > 0):
            t.weeks_to_target = math.ceil(abs(diff) / real_pace)
        else:
            t.warnings.append("Целевой вес уже достигнут — можно перейти на поддержание.")

    t.kcal = round(kcal / 10) * 10
    t.protein_g = round(PROTEIN_PER_KG[goal] * w)
    t.fat_g = round(t.kcal * FAT_SHARE / 9)
    t.carbs_g = max(round((t.kcal - t.protein_g * 4 - t.fat_g * 9) / 4), 0)
    return t
