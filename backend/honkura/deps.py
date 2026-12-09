"""Shared request helpers: database session, the logged-in user, permission checks."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session as DbSession

from . import security
from .config import Settings
from .errors import ApiError, forbidden
from .models import Session, User


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[DbSession]:
    yield from request.app.state.db.session()


def request_token(request: Request) -> str | None:
    """The login token, from the cookie (web app) or an Authorization header (Android app later)."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.cookies.get(security.COOKIE_NAME)


@dataclass
class Auth:
    user: User
    session: Session
    token: str


def get_auth(
    request: Request,
    db: DbSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Auth:
    token = request_token(request)
    found = security.lookup_session(db, token, settings.session_days) if token else None
    if found is None:
        raise ApiError(401, "not_logged_in", "Please log in.")
    sess, user = found
    return Auth(user=user, session=sess, token=token)


def current_user(auth: Auth = Depends(get_auth)) -> User:
    return auth.user


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise forbidden("Only an admin can do that.")
    return user


def require_permission(flag: str) -> Callable[..., User]:
    """Dependency that checks one per-user permission flag (admins always pass)."""

    def check(user: User = Depends(current_user)) -> User:
        if not (user.is_admin or getattr(user, flag)):
            raise forbidden("Your account is not allowed to do that. Ask the admin.")
        return user

    return check


@dataclass
class Paging:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def paging(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> Paging:
    return Paging(page, page_size)
