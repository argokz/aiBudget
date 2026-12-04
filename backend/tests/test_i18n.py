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


SERVER_SOURCES = [p for p in APP.rglob("*.py") if p.name not in ("i18n.py",)]
NOT_USER_FACING = {"JWT_SECRET не задан или короче 32 символов — задайте его в .env", "TELEGRAM_BOT_TOKEN не задан"}


def _error_template(node: ast.AST) -> str | None:
    """Русский текст ошибки как ключ: f"…{x}…" → "…{0}…"."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out, i = [], 0
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(part.value)
            else:
                out.append(f"{{{i}}}")
                i += 1
        return "".join(out)
    return None


def test_every_server_error_is_translated():
    from app.i18n import SERVER

    found = set()
    for path in SERVER_SOURCES:
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if not (name == "HTTPException" or name.endswith(("Error", "Rejected", "Configured"))):
                continue
            for arg in node.args:
                text = _error_template(arg)
                if text and re.search("[А-Яа-яЁё]", text) and text not in NOT_USER_FACING:
                    found.add(text)
    assert len(found) > 40
    assert sorted(found - set(SERVER)) == []
    # сохранённые в БД пометки и советы-замены
    from app.services.nutrition.swaps import RULES

    assert {r.text for r in RULES} <= set(SERVER)
    assert {"Не удалось определить категории — уточните вручную", "Внутренняя ошибка обработки чека"} <= set(SERVER)


def test_localize_stored_text():
    from app.i18n import lang_from_header, localize_text

    assert localize_text("en", "Не удалось оценить: Claude API недоступен (сеть)") == \
        "Couldn't estimate: Claude API is unreachable (network)"
    assert localize_text("kk", "Можно перевести до 12 000 ₸") == "12 000 ₸ дейін аударуға болады"
    assert localize_text("en", "Этот чек уже добавлен (№5)") == "This receipt has already been added (#5)"
    assert localize_text("en", "Не удалось определить категории — уточните вручную\n"
                               "Сумма позиций 100 не совпадает с итогом 120 — проверьте позиции") == \
        "Couldn't detect categories — please set them manually\nItems add up to 100, but the total is 120 — please check the items"
    assert localize_text("en", "неизвестный текст") == "неизвестный текст"
    assert localize_text("ru", "Чек не найден") == "Чек не найден" and localize_text("en", None) is None
    assert lang_from_header("kk-KZ,ru;q=0.8") == "kk" and lang_from_header("de-DE,en;q=0.5") == "en"
    assert lang_from_header(None) is None


@pytest.fixture
async def client(session):
    import httpx

    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_api_errors_follow_accept_language(client):
    body = {"email": "x@example.com", "password": "wrong-password"}
    r = await client.post("/auth/login", json=body, headers={"Accept-Language": "en"})
    assert r.status_code == 401 and r.json()["detail"] == "Wrong email or password"
    r = await client.post("/auth/login", json=body, headers={"Accept-Language": "kk"})
    assert r.json()["detail"] == "Email немесе құпиясөз қате"
    r = await client.post("/auth/login", json=body)
    assert r.json()["detail"] == "Неверный email или пароль"
    r = await client.get("/auth/me", headers={"Accept-Language": "en"})
    assert r.status_code == 401 and r.json()["detail"] == "Not authorised"
