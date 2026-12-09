"""Upload your own EPUB, PDF, CBZ and CBR files (L6)."""

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session as DbSession

from ..config import Settings
from ..deps import current_user, get_db, get_settings
from ..errors import ApiError
from ..files.naming import safe_name
from ..importer import SUPPORTED_EXTS, ImportResult, import_file
from ..models import User
from ..schemas import UploadOut

router = APIRouter(prefix="/uploads", tags=["uploads"])

CHUNK = 1024 * 1024


@router.post("", response_model=UploadOut)
def upload(
    files: list[UploadFile] = File(..., description="EPUB, PDF, CBZ or CBR files"),
    series_title: str | None = Form(None, max_length=500, description="put comic files into this series"),
    series_id: int | None = Form(None, description="put comic files into this existing series"),
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Imports each file and reports per file: imported, duplicate or failed (with the reason).
    Imported titles are added to your library."""
    if len(files) > 500:
        raise ApiError(413, "too_many_files", "Upload at most 500 files at a time.")
    limit = settings.max_upload_mb * 1024 * 1024
    results = []
    for upload_file in files:
        name = Path(upload_file.filename or "upload").name
        if Path(name).suffix.lower() not in SUPPORTED_EXTS:
            results.append(ImportResult(name, "failed", "Unsupported file type. Use EPUB, PDF, CBZ or CBR.").dict())
            continue
        staged = settings.data_dir / "tmp" / f"upload-{uuid.uuid4().hex}-{safe_name(name)}"
        size = 0
        too_big = False
        with open(staged, "wb") as out:
            while chunk := upload_file.file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    too_big = True
                    break
                out.write(chunk)
        if too_big:
            staged.unlink(missing_ok=True)
            results.append(ImportResult(name, "failed", f"Larger than the {settings.max_upload_mb} MB limit.").dict())
            continue
        results.append(import_file(db, settings, staged, name, user,
                                   series_title=(series_title or None), series_id=series_id).dict())
    return UploadOut(results=results)

