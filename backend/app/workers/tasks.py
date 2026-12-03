"""arq-воркер: `arq app.workers.tasks.WorkerSettings`."""

import logging

from arq import cron
from arq.connections import RedisSettings

from app.config import get_settings
from app.services.receipts.queue import run_and_notify
from app.services.scheduled import run_month_start_nudges, run_weekly_reports

logging.basicConfig(level=logging.INFO)


async def process_receipt_job(ctx, receipt_id: int, notify: bool = True) -> None:
    await run_and_notify(receipt_id, notify)


async def weekly_reports_job(ctx) -> None:
    await run_weekly_reports()


async def month_start_job(ctx) -> None:
    await run_month_start_nudges()


class WorkerSettings:
    functions = [process_receipt_job]
    cron_jobs = [
        # понедельник 10:00 по Алматы (UTC+5)
        cron(weekly_reports_job, weekday="mon", hour=5, minute=0, run_at_startup=False),
        # 1-е число, 11:00 по Алматы
        cron(month_start_job, day=1, hour=6, minute=0, run_at_startup=False),
    ]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url or "redis://localhost:6379")
    max_jobs = 10
    job_timeout = 300
