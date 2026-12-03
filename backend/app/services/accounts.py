"""Пользователи, хозяйства (семьи) и приглашения. Используется и API, и ботом."""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.models import Household, HouseholdMember, Invite, Role, User
from app.models.household import ROLE_RANK


class InviteError(Exception):
    pass


async def get_or_create_tg_user(
    session: AsyncSession, tg_id: int, name: str = "", language: str | None = None
) -> tuple[User, bool]:
    user = await session.scalar(select(User).where(User.tg_id == tg_id))
    if user:
        return user, False
    lang = language if language in {"ru", "kk", "en", "uz"} else "ru"
    user = User(tg_id=tg_id, name=name, language=lang)
    session.add(user)
    await session.flush()
    return user, True


async def create_household(
    session: AsyncSession, owner: User, name: str, currency: str | None = None, country: str | None = None
) -> Household:
    s = get_settings()
    household = Household(name=name, currency=currency or s.default_currency, country=country or s.default_country)
    session.add(household)
    await session.flush()
    session.add(HouseholdMember(household_id=household.id, user_id=owner.id, role=Role.owner))
    await session.flush()
    return household


async def ensure_default_household(session: AsyncSession, user: User) -> Household:
    """Каждому новому пользователю — личное хозяйство, чтобы можно было сразу сканировать чеки."""
    households = await list_user_households(session, user.id)
    if households:
        return households[0][0]
    return await create_household(session, user, name=user.name or "Моя семья")


async def list_user_households(session: AsyncSession, user_id: int) -> list[tuple[Household, Role]]:
    rows = await session.execute(
        select(Household, HouseholdMember.role)
        .join(HouseholdMember, HouseholdMember.household_id == Household.id)
        .where(HouseholdMember.user_id == user_id)
        .options(selectinload(Household.members).selectinload(HouseholdMember.user))
        .order_by(HouseholdMember.id)
    )
    return [(h, r) for h, r in rows.all()]


async def active_household(session: AsyncSession, user: User) -> tuple[Household, Role]:
    """Текущее хозяйство пользователя (для бота); создаёт личное, если нет ни одного."""
    households = await list_user_households(session, user.id)
    for h, role in households:
        if h.id == user.active_household_id:
            return h, role
    if not households:
        await create_household(session, user, name=user.name or "Моя семья")
        households = await list_user_households(session, user.id)
    h, role = households[0]
    user.active_household_id = h.id
    return h, role


async def get_membership(session: AsyncSession, household_id: int, user_id: int) -> HouseholdMember | None:
    return await session.scalar(
        select(HouseholdMember).where(
            HouseholdMember.household_id == household_id, HouseholdMember.user_id == user_id
        )
    )


def role_at_least(role: Role, required: Role) -> bool:
    return ROLE_RANK[role] <= ROLE_RANK[required]


async def create_invite(
    session: AsyncSession, household_id: int, created_by: int, role: Role = Role.member,
    max_uses: int = 5, ttl_hours: int = 72,
) -> Invite:
    if role == Role.owner:
        raise InviteError("Нельзя пригласить второго владельца")
    invite = Invite(
        household_id=household_id,
        code=secrets.token_urlsafe(9),
        role=role,
        created_by=created_by,
        expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
        max_uses=max_uses,
    )
    session.add(invite)
    await session.flush()
    return invite


def telegram_invite_link(code: str) -> str | None:
    username = get_settings().telegram_bot_username
    return f"https://t.me/{username}?start=join_{code}" if username else None


async def accept_invite(session: AsyncSession, code: str, user: User) -> Household:
    invite = await session.scalar(select(Invite).where(Invite.code == code).with_for_update())
    if invite is None:
        raise InviteError("Приглашение не найдено")
    expires_at = invite.expires_at if invite.expires_at.tzinfo else invite.expires_at.replace(tzinfo=UTC)
    if expires_at < datetime.now(UTC) or invite.used_count >= invite.max_uses:
        raise InviteError("Приглашение истекло")
    household = await session.get(Household, invite.household_id)
    if await get_membership(session, invite.household_id, user.id) is None:
        session.add(HouseholdMember(household_id=invite.household_id, user_id=user.id, role=invite.role))
        invite.used_count += 1
    user.active_household_id = invite.household_id
    await session.flush()
    return household
