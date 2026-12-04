from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.config import get_settings
from app.models import User
from app.schemas.auth import LoginIn, RegisterIn, TelegramLoginIn, TelegramWebAppIn, TokenOut, UserOut, UserUpdate
from app.security import (
    create_access_token,
    hash_password,
    verify_password,
    verify_telegram_login,
    verify_telegram_webapp,
)
from app.services.accounts import ensure_default_household, get_or_create_tg_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenOut, status_code=201)
async def register(body: RegisterIn, session: SessionDep):
    email = body.email.lower()
    if await session.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email уже зарегистрирован")
    user = User(email=email, password_hash=hash_password(body.password), name=body.name, language=body.language)
    session.add(user)
    await session.flush()
    await ensure_default_household(session, user)
    await session.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, session: SessionDep):
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not user.password_hash or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный email или пароль")
    return TokenOut(access_token=create_access_token(user.id))


def _bot_token() -> str:
    token = get_settings().telegram_bot_token
    if not token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Вход через Telegram не настроен")
    return token


@router.post("/telegram", response_model=TokenOut)
async def telegram_login(body: TelegramLoginIn, session: SessionDep):
    data = {k: str(v) for k, v in body.model_dump().items() if v is not None}
    if not verify_telegram_login(data, _bot_token()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверная подпись Telegram")
    name = " ".join(filter(None, [body.first_name, body.last_name]))
    user, created = await get_or_create_tg_user(session, body.id, name)
    if created:
        await ensure_default_household(session, user)
    await session.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.post("/telegram-webapp", response_model=TokenOut)
async def telegram_webapp_login(body: TelegramWebAppIn, session: SessionDep):
    import json

    fields = verify_telegram_webapp(body.init_data, _bot_token())
    if fields is None or "user" not in fields:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверная подпись Telegram")
    tg_user = json.loads(fields["user"])
    name = " ".join(filter(None, [tg_user.get("first_name"), tg_user.get("last_name")]))
    user, created = await get_or_create_tg_user(session, int(tg_user["id"]), name, tg_user.get("language_code"))
    if created:
        await ensure_default_household(session, user)
    await session.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(body: UserUpdate, user: CurrentUser, session: SessionDep):
    """Имя и язык интерфейса (ru / kk / en / uz) — язык нужен и боту, и отчётам."""
    if body.name is not None:
        user.name = body.name.strip()
    if body.language is not None:
        user.language = body.language
    await session.commit()
    return user
