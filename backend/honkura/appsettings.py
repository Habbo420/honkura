"""Server-wide settings that admins change in the web app, stored in the database."""

from copy import deepcopy

from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .models import AppSetting

# How often followed series are checked for new chapters. 0 turns the checks off.
CHECK_INTERVAL_DEFAULT = 6


def defaults(settings: Settings) -> dict:
    return {
        "check_interval_hours": CHECK_INTERVAL_DEFAULT,
        "suwayomi": {"url": settings.suwayomi_url, "username": "", "password": ""},
    }


def get(db: DbSession, settings: Settings, key: str):
    row = db.get(AppSetting, key)
    value = deepcopy(defaults(settings)[key])
    if row is None:
        return value
    if isinstance(value, dict):
        return {**value, **(row.value.get("v") or {})}
    return row.value.get("v", value)


def put(db: DbSession, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value={"v": value}))
    else:
        row.value = {"v": value}
    db.flush()
