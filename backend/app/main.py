import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api import analytics, auth, health, households, money, receipts
from app.config import get_settings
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
for r in (auth.router, households.router, receipts.router, analytics.router, money.router, health.router):
    app.include_router(r)


@app.get("/health")
async def health():
    return {"status": "ok"}
