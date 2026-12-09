"""Backups page for admins: when the last one was made, make one now, download one, change the schedule."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from .. import appsettings, backup
from ..config import Settings
from ..deps import get_db, get_settings, require_admin
from ..errors import ApiError, not_found
from ..models import User

router = APIRouter(tags=["backups"])


class BackupItem(BaseModel):
    name: str
    size: int
    created_at: datetime


class BackupsOut(BaseModel):
    enabled: bool
    every_hours: int
    keep: int
    running: bool
    last_error: str | None
    items: list[BackupItem]


class BackupSettingsIn(BaseModel):
    enabled: bool | None = None
    every_hours: int | None = Field(None, ge=1, le=24 * 30)
    keep: int | None = Field(None, ge=1, le=365)


def _out(request: Request, db: DbSession, settings: Settings) -> BackupsOut:
    conf = appsettings.get(db, settings, "backup")
    runner = request.app.state.backups
    items = [BackupItem(name=p.name, size=p.stat().st_size, created_at=datetime.fromtimestamp(p.stat().st_mtime, timezone.utc))
             for p in backup.list_backups(settings)]
    return BackupsOut(**conf, running=runner.running, last_error=runner.last_error, items=items)


@router.get("/backups", response_model=BackupsOut)
def list_all(request: Request, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
             settings: Settings = Depends(get_settings)):
    return _out(request, db, settings)


@router.patch("/backups/settings", response_model=BackupsOut)
def change(body: BackupSettingsIn, request: Request, _admin: User = Depends(require_admin),
           db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    conf = appsettings.get(db, settings, "backup")
    appsettings.put(db, "backup", {**conf, **body.model_dump(exclude_none=True)})
    db.commit()
    return _out(request, db, settings)


@router.post("/backups", response_model=BackupsOut, status_code=201)
def run_now(request: Request, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
            settings: Settings = Depends(get_settings)):
    try:
        request.app.state.backups.run_now()
    except backup.BackupError as e:
        raise ApiError(500, "backup_failed", str(e)) from e
    return _out(request, db, settings)


@router.get("/backups/{name}")
def download(name: str, _admin: User = Depends(require_admin), settings: Settings = Depends(get_settings)):
    if "/" in name or not name.startswith(backup.PREFIX) or not name.endswith(backup.SUFFIX):
        raise not_found("backup")
    path = backup.folder(settings) / name
    if not path.is_file():
        raise not_found("backup")
    return FileResponse(path, media_type="application/gzip", filename=name)
