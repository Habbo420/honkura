"""Shapes of API requests and responses."""

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,32}$"


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int


def _norm_username(v: str) -> str:
    return v.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Literal["admin", "user"]
    can_download: bool
    can_add_sources: bool
    can_torrent: bool
    disabled: bool
    created_at: datetime


class SetupStatus(BaseModel):
    needs_setup: bool  # true until the first (admin) account exists


class RegisterIn(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=256)

    _norm = field_validator("username")(_norm_username)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    device: str | None = Field(None, max_length=64)
    # Ask for the token in the reply (for non-browser clients). Browsers use the cookie.
    want_token: bool = False

    _norm = field_validator("username")(_norm_username)


class LoginOut(BaseModel):
    user: UserOut
    token: str | None = None


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class UserCreateIn(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=256)
    role: Literal["admin", "user"] = "user"
    can_download: bool = True
    can_add_sources: bool = False
    can_torrent: bool = False

    _norm = field_validator("username")(_norm_username)


class UserUpdateIn(BaseModel):
    role: Literal["admin", "user"] | None = None
    can_download: bool | None = None
    can_add_sources: bool | None = None
    can_torrent: bool | None = None
    disabled: bool | None = None
    # Admin sets a new password for the user (for a forgotten password).
    password: str | None = Field(None, min_length=8, max_length=256)


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    data_dir_writable: bool
