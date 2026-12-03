from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.household import Role


class HouseholdIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(default="KZT", pattern="^[A-Z]{3}$")
    country: str = Field(default="KZ", pattern="^[A-Z]{2}$")


class MemberOut(BaseModel):
    user_id: int
    name: str
    role: Role


class HouseholdOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    currency: str
    country: str
    my_role: Role | None = None
    members: list[MemberOut] = []


class InviteIn(BaseModel):
    role: Role = Role.member
    max_uses: int = Field(default=5, ge=1, le=50)
    ttl_hours: int = Field(default=72, ge=1, le=24 * 30)


class InviteOut(BaseModel):
    code: str
    role: Role
    expires_at: datetime
    max_uses: int
    telegram_link: str | None = None


class RoleUpdateIn(BaseModel):
    role: Role
