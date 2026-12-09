"""Admin user management (A1, A4)."""

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..deps import Paging, get_db, paging, require_admin
from ..errors import ApiError, not_found
from ..models import User
from ..schemas import Page, UserCreateIn, UserOut, UserUpdateIn

router = APIRouter(prefix="/users", tags=["users (admin)"])


def _other_active_admins(db: DbSession, user_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(User)
        .where(User.role == "admin", User.disabled.is_(False), User.id != user_id)
    ) or 0


@router.get("", response_model=Page[UserOut])
def list_users(
    p: Paging = Depends(paging),
    db: DbSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    total = db.scalar(select(func.count()).select_from(User)) or 0
    users = db.scalars(select(User).order_by(User.username).offset(p.offset).limit(p.page_size)).all()
    return Page(items=[UserOut.model_validate(u) for u in users], page=p.page, page_size=p.page_size, total=total)


@router.post("", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreateIn,
    db: DbSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise ApiError(409, "username_taken", "That username is already taken.")
    user = User(
        username=body.username,
        password_hash=security.hash_password(body.password),
        role=body.role,
        can_download=body.can_download,
        can_add_sources=body.can_add_sources,
        can_torrent=body.can_torrent,
    )
    db.add(user)
    db.commit()
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: DbSession = Depends(get_db), _admin: User = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("user")
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserUpdateIn,
    db: DbSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("user")

    losing_admin = user.is_admin and not user.disabled and (
        body.role == "user" or body.disabled is True
    )
    if losing_admin and _other_active_admins(db, user.id) == 0:
        raise ApiError(409, "last_admin", "There must always be at least one active admin.")

    for field in ("role", "can_download", "can_add_sources", "can_torrent", "disabled"):
        value = getattr(body, field)
        if value is not None:
            setattr(user, field, value)
    if body.password is not None:
        user.password_hash = security.hash_password(body.password)
    if body.disabled or body.password is not None:
        # Disabling or resetting a password logs that person out everywhere.
        security.delete_user_sessions(db, user.id)
    db.commit()
    return user


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: DbSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Deletes the account and its library, folders and progress. Files on disk stay."""
    user = db.get(User, user_id)
    if user is None:
        raise not_found("user")
    if user.is_admin and _other_active_admins(db, user.id) == 0:
        raise ApiError(409, "last_admin", "There must always be at least one active admin.")
    db.delete(user)
    db.commit()
