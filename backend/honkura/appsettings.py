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
        "novel_repos": [],  # addresses of novel plugin lists (LNReader format)
        "websites": [],  # [{id, name, url}]: sites to browse for magnet links
        "backup": {"enabled": True, "every_hours": 24, "keep": 14},
        "suwayomi": {"url": settings.suwayomi_url, "username": "", "password": ""},
        "prowlarr": {"url": settings.prowlarr_url, "api_key": ""},
        "qbittorrent": {
            "engine": "transmission",  # or "qbittorrent"
            "url": settings.qbittorrent_url, "username": "", "password": "",
            "category": "honkura",
            "save_path": settings.torrent_save_path,  # as qBittorrent sees it; empty = qBittorrent's default
            "path_from": "", "path_to": "",  # folder mapping when qBittorrent and Honkura see different paths
            "only_book_files": True,  # skip extras in a torrent (scans, audio...) when it has book files
            "remove_after_import": False,  # keep seeding by default
        },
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
