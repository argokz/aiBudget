import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import analytics, auth, health, households, money, receipts
from app.config import get_settings
from app.i18n import lang_from_header, localize_text, request_lang
from app.db import SessionLocal
from app.services.categories import seed_categories

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if len(get_settings().jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET не задан или короче 32 символов — задайте его в .env")
    async with SessionLocal() as session:
        await seed_categories(session)
    yield


app = FastAPI(title=get_settings().app_name, version="0.1.0", lifespan=lifespan)
# Сжатие ответов: списки чеков и аналитика уменьшаются в 5–10 раз — важно для слабого интернета.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Flutter web / Telegram Mini App; сузить для продакшена
    allow_methods=["*"],
    allow_headers=["*"],
    max_age=86400,  # браузер запоминает предварительный CORS-запрос на сутки — минус лишний запрос на каждый вызов
)


@app.middleware("http")
async def set_request_lang(request: Request, call_next):
    token = request_lang.set(lang_from_header(request.headers.get("accept-language")) or "ru")
    try:
        return await call_next(request)
    finally:
        request_lang.reset(token)


@app.exception_handler(StarletteHTTPException)
async def localized_http_error(request: Request, exc: StarletteHTTPException):
    """Текст ошибки — на языке клиента (Accept-Language: ru / kk / en)."""
    detail = exc.detail
    if isinstance(detail, str):
        detail = localize_text(lang_from_header(request.headers.get("accept-language")), detail)
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


for r in (auth.router, households.router, receipts.router, analytics.router, money.router, health.router):
    app.include_router(r)


@app.get("/health")
async def health():
    return {"status": "ok"}
