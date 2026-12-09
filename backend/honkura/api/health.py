"""Health check: is the server, database and data folder OK? No login needed."""

import os

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session as DbSession

from .. import __version__
from ..config import Settings
from ..deps import get_db, get_settings
from ..schemas import Health

router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def health(response: Response, db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    writable = os.access(settings.data_dir, os.W_OK)
    ok = db_ok and writable
    if not ok:
        response.status_code = 503
    return Health(
        status="ok" if ok else "degraded",
        version=__version__,
        database="ok" if db_ok else "error",
        data_dir_writable=writable,
    )
