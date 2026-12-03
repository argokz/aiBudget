"""Ручной запуск задач по расписанию (если arq-воркер не используется, например через системный cron).

    .venv/bin/python -m scripts.run_scheduled weekly     # еженедельный отчёт
    .venv/bin/python -m scripts.run_scheduled leftover   # напоминание об остатке лимита
"""

import asyncio
import sys

from app.services.scheduled import run_month_start_nudges, run_weekly_reports


def main() -> None:
    job = sys.argv[1] if len(sys.argv) > 1 else ""
    if job == "weekly":
        print("Отправлено сообщений:", asyncio.run(run_weekly_reports()))
    elif job == "leftover":
        print("Отправлено сообщений:", asyncio.run(run_month_start_nudges()))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
