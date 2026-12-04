from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.i18n import lang_from_header
from app.models import HouseholdMember, Role, User
from app.security import decode_access_token
from app.services.accounts import get_membership, role_at_least

SessionDep = Annotated[AsyncSession, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    session: SessionDep, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> User:
    user_id = decode_access_token(creds.credentials) if creds else None
    user = await session.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Не авторизован")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_lang(request: Request) -> str:
    """Язык ответа: Accept-Language от приложения (ru / kk / en), иначе русский."""
    return lang_from_header(request.headers.get("accept-language")) or "ru"


Lang = Annotated[str, Depends(get_lang)]


def require_member(min_role: Role = Role.child):
    async def dep(
        session: SessionDep, user: CurrentUser, household_id: Annotated[int, Path()]
    ) -> HouseholdMember:
        member = await get_membership(session, household_id, user.id)
        if member is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Хозяйство не найдено")
        if not role_at_least(member.role, min_role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
        return member

    return dep


Member = Annotated[HouseholdMember, Depends(require_member())]
Editor = Annotated[HouseholdMember, Depends(require_member(Role.member))]
Admin = Annotated[HouseholdMember, Depends(require_member(Role.admin))]
