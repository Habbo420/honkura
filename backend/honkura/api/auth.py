"""Login, logout, first-time setup (A1, A2)."""

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..config import Settings
from ..deps import Auth, get_auth, get_db, get_settings
from ..errors import ApiError
from ..models import User
from ..schemas import LoginIn, LoginOut, PasswordChangeIn, PrefsIn, RegisterIn, SetupStatus, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# --- simple brute-force guard: 5 wrong passwords in 15 minutes locks that name+address out ---
_FAIL_LIMIT = 5
_FAIL_WINDOW = 15 * 60
_failures: dict[tuple[str, str], list[float]] = defaultdict(list)


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


def _recent_failures(key: tuple[str, str]) -> list[float]:
    cutoff = time.monotonic() - _FAIL_WINDOW
    fails = [t for t in _failures.get(key, []) if t > cutoff]
    if fails:
        _failures[key] = fails
    else:
        _failures.pop(key, None)
    return fails


def _set_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        security.COOKIE_NAME,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,  # page scripts can't read it
        samesite="strict",  # other websites can't make the browser use it
        secure=settings.secure_cookies,
        path="/",
    )


def _user_count(db: DbSession) -> int:
    return db.scalar(select(func.count()).select_from(User)) or 0


@router.get("/setup", response_model=SetupStatus)
def setup_status(db: DbSession = Depends(get_db)):
    """Tells the web app whether to show 'create the admin account' instead of login."""
    return SetupStatus(needs_setup=_user_count(db) == 0)


@router.post("/register", response_model=LoginOut, status_code=201)
def register_first_admin(
    body: RegisterIn,
    response: Response,
    db: DbSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Only works while there are no accounts: the first person becomes admin.
    After that, the admin creates accounts under /users."""
    if _user_count(db) > 0:
        raise ApiError(403, "registration_closed", "Ask the admin to create an account for you.")
    user = User(username=body.username, password_hash=security.hash_password(body.password),
                role="admin", can_download=True, can_add_sources=True, can_torrent=True)
    db.add(user)
    try:
        db.flush()
        race = _user_count(db) > 1  # two people hit setup at the same moment
    except IntegrityError:
        race = True
    if race:
        db.rollback()
        raise ApiError(403, "registration_closed", "Ask the admin to create an account for you.")
    token = security.create_session(db, user, settings.session_days, None)
    db.commit()
    _set_cookie(response, token, settings)
    return LoginOut(user=UserOut.model_validate(user))


@router.post("/login", response_model=LoginOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: DbSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    key = (_client(request), body.username)
    if len(_recent_failures(key)) >= _FAIL_LIMIT:
        raise ApiError(429, "too_many_attempts", "Too many wrong passwords. Try again in 15 minutes.")

    user = db.scalar(select(User).where(User.username == body.username))
    ok = security.verify_password(user.password_hash if user else None, body.password)
    if not ok or user is None:
        _failures[key].append(time.monotonic())
        raise ApiError(401, "bad_credentials", "Wrong username or password.")
    if user.disabled:
        raise ApiError(403, "account_disabled", "This account is disabled. Ask the admin.")

    _failures.pop(key, None)
    if security.needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(body.password)
    token = security.create_session(db, user, settings.session_days, body.device)
    db.commit()
    _set_cookie(response, token, settings)
    return LoginOut(user=UserOut.model_validate(user), token=token if body.want_token else None)


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    auth: Auth = Depends(get_auth),
    db: DbSession = Depends(get_db),
):
    security.delete_session(db, auth.token)
    db.commit()
    response.delete_cookie(security.COOKIE_NAME, path="/")


@router.get("/me", response_model=UserOut)
def me(auth: Auth = Depends(get_auth)):
    return auth.user


@router.patch("/me", response_model=UserOut)
def update_prefs(body: PrefsIn, auth: Auth = Depends(get_auth), db: DbSession = Depends(get_db)):
    """Your own choices: whether manga/comics and books show in your library. At least one stays on."""
    user = db.get(User, auth.user.id)
    manga = user.show_manga if body.show_manga is None else body.show_manga
    books = user.show_books if body.show_books is None else body.show_books
    if not manga and not books:
        raise ApiError(400, "nothing_to_show", "Keep at least one of Manga/Comic and Books turned on.")
    user.show_manga, user.show_books = manga, books
    db.commit()
    return user


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChangeIn,
    auth: Auth = Depends(get_auth),
    db: DbSession = Depends(get_db),
):
    """Change your own password. Logs out your other devices."""
    user = db.get(User, auth.user.id)
    if not security.verify_password(user.password_hash, body.current_password):
        raise ApiError(400, "bad_credentials", "Your current password is wrong.")
    user.password_hash = security.hash_password(body.new_password)
    security.delete_user_sessions(db, user.id, keep_id=auth.session.id)
    db.commit()
