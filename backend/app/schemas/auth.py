from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=120)
    language: str = Field(default="ru", pattern="^(ru|kk|en|uz)$")


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TelegramLoginIn(BaseModel):
    """Поля Telegram Login Widget как есть."""

    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None
    auth_date: int
    hash: str


class TelegramWebAppIn(BaseModel):
    init_data: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str | None
    tg_id: int | None
    name: str
    language: str


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    language: str | None = Field(default=None, pattern="^(ru|kk|en|uz)$")
