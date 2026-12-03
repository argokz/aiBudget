from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import Admin, CurrentUser, Member, SessionDep
from app.models import Household, HouseholdMember, Role
from app.schemas.household import HouseholdIn, HouseholdOut, InviteIn, InviteOut, MemberOut, RoleUpdateIn
from app.services.accounts import (
    InviteError,
    accept_invite,
    create_household,
    create_invite,
    list_user_households,
    telegram_invite_link,
)

router = APIRouter(prefix="/households", tags=["households"])


def _out(h: Household, role: Role | None) -> HouseholdOut:
    return HouseholdOut(
        id=h.id, name=h.name, currency=h.currency, country=h.country, my_role=role,
        members=[MemberOut(user_id=m.user_id, name=m.user.name, role=m.role) for m in h.members],
    )


@router.get("", response_model=list[HouseholdOut])
async def my_households(user: CurrentUser, session: SessionDep):
    return [_out(h, r) for h, r in await list_user_households(session, user.id)]


@router.post("", response_model=HouseholdOut, status_code=201)
async def create(body: HouseholdIn, user: CurrentUser, session: SessionDep):
    h = await create_household(session, user, body.name, body.currency, body.country)
    await session.commit()
    return next(_out(x, r) for x, r in await list_user_households(session, user.id) if x.id == h.id)


@router.patch("/{household_id}", response_model=HouseholdOut)
async def update(household_id: int, body: HouseholdIn, member: Admin, session: SessionDep):
    h = await session.get(Household, household_id)
    h.name, h.currency, h.country = body.name, body.currency, body.country
    await session.commit()
    rows = await list_user_households(session, member.user_id)
    return next(_out(x, r) for x, r in rows if x.id == household_id)


@router.post("/{household_id}/invites", response_model=InviteOut, status_code=201)
async def invite(household_id: int, body: InviteIn, member: Admin, session: SessionDep):
    try:
        inv = await create_invite(session, household_id, member.user_id, body.role, body.max_uses, body.ttl_hours)
    except InviteError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await session.commit()
    return InviteOut(
        code=inv.code, role=inv.role, expires_at=inv.expires_at, max_uses=inv.max_uses,
        telegram_link=telegram_invite_link(inv.code),
    )


@router.post("/join/{code}", response_model=HouseholdOut)
async def join(code: str, user: CurrentUser, session: SessionDep):
    try:
        h = await accept_invite(session, code, user)
    except InviteError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await session.commit()
    return next(_out(x, r) for x, r in await list_user_households(session, user.id) if x.id == h.id)


async def _target(session, household_id: int, user_id: int) -> HouseholdMember:
    target = await session.scalar(
        select(HouseholdMember).where(
            HouseholdMember.household_id == household_id, HouseholdMember.user_id == user_id
        )
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Участник не найден")
    return target


@router.patch("/{household_id}/members/{user_id}", status_code=204)
async def change_role(household_id: int, user_id: int, body: RoleUpdateIn, member: Admin, session: SessionDep):
    target = await _target(session, household_id, user_id)
    if Role.owner in (target.role, body.role) and member.role != Role.owner:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Только владелец может передать владение")
    if body.role == Role.owner:
        member.role = Role.admin  # передача владения
    target.role = body.role
    await session.commit()


@router.delete("/{household_id}/members/{user_id}", status_code=204)
async def remove_member(household_id: int, user_id: int, member: Member, session: SessionDep):
    target = await _target(session, household_id, user_id)
    leaving_self = user_id == member.user_id
    if target.role == Role.owner:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Владелец не может покинуть хозяйство — передайте владение")
    if not leaving_self and member.role not in (Role.owner, Role.admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
    await session.delete(target)
    await session.commit()
