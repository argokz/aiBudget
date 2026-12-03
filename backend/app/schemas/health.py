from datetime import date

from pydantic import BaseModel, Field

from app.models import Activity, FoodSource, Meal, Sex, WeightGoal
from app.schemas.receipt import UtcDatetime


class ProfileIn(BaseModel):
    sex: Sex | None = None
    birth_year: int | None = Field(default=None, ge=1920, le=2025)
    height_cm: float | None = Field(default=None, ge=90, le=250)
    activity: Activity = Activity.light
    goal: WeightGoal = WeightGoal.maintain
    target_weight_kg: float | None = Field(default=None, ge=25, le=300)
    pace_kg_week: float = Field(default=0.5, gt=0, le=1.5)
    tips_enabled: bool = True
    weight_kg: float | None = Field(default=None, ge=25, le=300, description="текущий вес — запишется в журнал")


class TargetsOut(BaseModel):
    ready: bool
    missing: list[str]
    age: int | None
    weight_kg: float | None
    bmi: float | None
    bmi_category: str | None
    bmr: int | None
    tdee: int | None
    goal: WeightGoal
    kcal: int | None
    protein_g: int | None
    fat_g: int | None
    carbs_g: int | None
    weeks_to_target: int | None
    warnings: list[str]
    disclaimer: str


class ProfileOut(BaseModel):
    sex: Sex | None
    birth_year: int | None
    height_cm: float | None
    activity: Activity
    goal: WeightGoal
    target_weight_kg: float | None
    pace_kg_week: float
    tips_enabled: bool
    weight_kg: float | None
    targets: TargetsOut


class WeightIn(BaseModel):
    weight_kg: float = Field(ge=25, le=300)
    day: date | None = None


class WeightOut(BaseModel):
    day: date
    weight_kg: float


class FoodIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    grams: float | None = Field(default=None, gt=0, le=5000)
    kcal: float = Field(ge=0, le=10000)
    protein_g: float = Field(default=0, ge=0, le=1000)
    fat_g: float = Field(default=0, ge=0, le=1000)
    carbs_g: float = Field(default=0, ge=0, le=2000)
    meal: Meal | None = None
    day: date | None = None
    source: FoodSource = FoodSource.manual


class FoodFromProductIn(BaseModel):
    product_id: int
    grams: float = Field(gt=0, le=5000)
    meal: Meal | None = None
    day: date | None = None


class FoodTextIn(BaseModel):
    text: str = Field(min_length=2, max_length=500)


class FoodEntryOut(BaseModel):
    id: int
    day: date
    meal: Meal
    title: str
    grams: float | None
    kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float
    source: FoodSource
    created_at: UtcDatetime


class DayOut(BaseModel):
    day: date
    entries: list[FoodEntryOut]
    kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float
    by_meal: dict[str, float]
    targets: TargetsOut


class EstimatedFoodOut(BaseModel):
    title: str
    grams: float
    kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float


class EstimateOut(BaseModel):
    is_food: bool
    items: list[EstimatedFoodOut]
    confidence: str
    note: str | None


class PantryItemOut(BaseModel):
    product_id: int
    name: str
    generic_name: str
    bought_at: UtcDatetime
    quantity: float
    unit: str
    kcal_100g: float | None
    net_weight_g: float | None
    health_score: int | None


class RecipeOut(BaseModel):
    title: str
    minutes: int
    servings: int
    kcal_per_serving: int
    protein_g: int
    fat_g: int
    carbs_g: int
    uses: list[str]
    need_to_buy: list[str]
    steps: list[str]
    healthy_note: str


class RecipesOut(BaseModel):
    day: date | None
    recipes: list[RecipeOut]
    pantry_size: int


class SwapTipOut(BaseModel):
    topic: str
    items: list[str]
    kcal: int
    sugar_g: int
    text: str
