"""Постановка чека в обработку: через arq/Redis, если настроен, иначе фоновой задачей в процессе."""

import asyncio
import logging

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.i18n import t
from app.models import Household, HouseholdMember, ReceiptStatus, User
from app.services.budgets import check_budget_alerts
from app.services.notify import send_telegram
from app.services.nutrition.swaps import push_tip_for_receipt
from app.services.receipts.pipeline import process_receipt
from app.services.receipts.summary import receipt_summary

log = logging.getLogger(__name__)
_local_tasks: set[asyncio.Task] = set()
_pool = None


async def _budget_alerts(session, receipt) -> None:
    """После нового чека — предупредить всю семью о приближении к лимитам."""
    if receipt.status not in (ReceiptStatus.done, ReceiptStatus.needs_review):
        return
    household = await session.get(Household, receipt.household_id)
    messages = await check_budget_alerts(session, household, receipt.purchased_at)
    if not messages:
        return
    members = (
        await session.scalars(
            select(User).join(HouseholdMember, HouseholdMember.user_id == User.id).where(
                HouseholdMember.household_id == household.id, User.tg_id.is_not(None)
            )
        )
    ).all()
    for user in members:
        await send_telegram(user.tg_id, f"«{household.name}»\n" + "\n".join(m.text(user.language) for m in messages))


async def run_and_notify(receipt_id: int, notify: bool = True) -> None:
    async with SessionLocal() as session:
        receipt = await process_receipt(session, receipt_id)
        try:
            await _budget_alerts(session, receipt)
        except Exception:  # предупреждения не должны ломать обработку чека
            log.exception("budget alerts failed for receipt %s", receipt_id)
        if not notify or receipt.user_id is None:
            return
        user = await session.get(User, receipt.user_id)
        if user and user.tg_id:
            text = receipt_summary(receipt, user.language)
            if receipt.status in (ReceiptStatus.done, ReceiptStatus.needs_review):
                try:
                    if tip := await push_tip_for_receipt(session, receipt, user.id, user.language):
                        text += "\n\n" + tip
                except Exception:
                    log.exception("swap tip failed for receipt %s", receipt_id)
            await send_telegram(
                user.tg_id,
                text,
                reply_markup={"inline_keyboard": [[
                    {"text": t(user.language, "Позиции"), "callback_data": f"items:{receipt.id}"},
                    {"text": t(user.language, "Удалить"), "callback_data": f"del:{receipt.id}"},
                ]]},
            )


async def enqueue_receipt(receipt_id: int, notify: bool = True) -> None:
    global _pool
    s = get_settings()
    if s.redis_url:
        from arq import create_pool
        from arq.connections import RedisSettings

        if _pool is None:
            _pool = await create_pool(RedisSettings.from_dsn(s.redis_url))
        await _pool.enqueue_job("process_receipt_job", receipt_id, notify)
        return
    task = asyncio.create_task(run_and_notify(receipt_id, notify))
    _local_tasks.add(task)
    task.add_done_callback(_local_tasks.discard)
