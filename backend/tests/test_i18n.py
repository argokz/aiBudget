"""Тексты бота и уведомлений на ru / kk / en."""

import ast
import re
from pathlib import Path

import pytest

from app.bot import main as bot
from app.i18n import EN, KK, category_name, t, unit_label, variants

APP = Path(__file__).resolve().parents[1] / "app"
SOURCES = [APP / "bot" / "main.py", APP / "services" / "receipts" / "summary.py", APP / "services" / "budgets.py",
           APP / "services" / "receipts" / "queue.py", APP / "services" / "scheduled.py"]


def used_keys() -> set[str]:
    """Строки-ключи: 2-й аргумент t(…), аргумент variants(…), плюс справка, меню команд и приёмы пищи."""
    keys: set[str] = set()
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            pos = {"t": 1, "variants": 0}.get(node.func.id)
            if pos is None or len(node.args) <= pos:
                continue
            arg = node.args[pos]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
            elif isinstance(arg, ast.IfExp):
                keys |= {a.value for a in (arg.body, arg.orelse) if isinstance(a, ast.Constant)}
    keys.add(bot.HELP)
    keys |= {d for _, d in bot.COMMANDS}
    keys |= set(bot.MEAL_TITLE.values())
    return keys


def placeholders(s: str) -> set[str]:
    return set(re.findall(r"\{\d+\}", s))


@pytest.mark.parametrize("name,table", [("kk", KK), ("en", EN)])
def test_every_bot_string_is_translated(name, table):
    keys = used_keys()
    assert len(keys) > 80
    missing = sorted(k for k in keys if k not in table)
    assert not missing, f"нет перевода ({name}): {missing[:5]}"
    for k in keys:
        assert placeholders(table[k]) == placeholders(k), f"подстановки ({name}): {k!r}"


def test_t_and_helpers():
    assert t("en", "Чек №{0}", 7) == "Receipt #7"
    assert t("kk", "Чек №{0}", 7) == "№7 чек"
    assert t("uz", "Позиции") == "Позиции"  # нет словаря → русский
    assert t(None, "строка без перевода") == "строка без перевода"
    assert variants("🛒 Список") == {"🛒 Список", "🛒 Тізім", "🛒 List"}
    assert category_name("food.dairy", "en") == "Dairy & eggs"
    assert category_name(None, "kk", "Все расходы") == "Барлық шығын"
    assert unit_label("kg", "en") == "kg" and unit_label(None, "kk") == "дана"
    # клавиатура каждого языка ловится обработчиками
    for lang in ("ru", "kk", "en"):
        labels = {b.text for row in bot.main_kb(lang).keyboard for b in row}
        assert t(lang, "📊 Статистика") in labels
