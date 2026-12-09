"""Passwords (argon2) and login sessions."""

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from .models import Session, User, utcnow

_hasher = PasswordHasher()
# Checked against when the username does not exist, so a wrong username takes as
# long as a wrong password and does not reveal which accounts exist.
_DUMMY_HASH = _hasher.hash("honkura-dummy-password")

COOKIE_NAME = "honkura_session"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def _token_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: DbSession, user: User, days: int, device: str | None) -> str:
    """Create a login and return its secret token (only the hash is stored)."""
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(Session(
        id=_token_id(token),
        user_id=user.id,
        device=(device or None),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=days),
    ))
    return token


def lookup_session(db: DbSession, token: str, days: int) -> tuple[Session, User] | None:
    """Find a valid login for a token, sliding its expiry forward. None if invalid."""
    row = db.execute(
        select(Session, User).join(User, User.id == Session.user_id).where(Session.id == _token_id(token))
    ).first()
    if row is None:
        return None
    sess, user = row
    now = utcnow()
    if sess.expires_at <= now or user.disabled:
        db.delete(sess)
        db.commit()
        return None
    # Only write to the database about once an hour per login.
    if now - sess.last_seen_at > timedelta(hours=1):
        sess.last_seen_at = now
        sess.expires_at = now + timedelta(days=days)
        db.commit()
    return sess, user


def delete_session(db: DbSession, token: str) -> None:
    db.execute(delete(Session).where(Session.id == _token_id(token)))


def delete_user_sessions(db: DbSession, user_id: int, keep_id: str | None = None) -> None:
    stmt = delete(Session).where(Session.user_id == user_id)
    if keep_id:
        stmt = stmt.where(Session.id != keep_id)
    db.execute(stmt)
