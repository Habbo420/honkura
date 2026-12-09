"""Background jobs (conversions now; downloads later) and the PDF -> EPUB convert action."""

import subprocess
from datetime import datetime
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session as DbSession

from ..deps import Paging, current_user, get_db, paging, require_permission
from ..errors import ApiError, not_found
from ..files.pdf2epub import calibre_path
from ..models import Book, BookFile, Job, User, utcnow
from ..schemas import Page

router = APIRouter(tags=["jobs and conversion"])


class JobOut(BaseModel):
    id: int
    kind: str
    label: str | None
    state: Literal["queued", "running", "paused", "done", "failed", "cancelled"]
    book_id: int | None
    series_id: int | None
    progress: float
    message: str | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class ConvertIn(BaseModel):
    to: Literal["epub"] = "epub"
    engine: Literal["auto", "calibre", "builtin"] = "auto"


class Engines(BaseModel):
    calibre: bool
    calibre_version: str | None
    builtin: bool = True


def _out(job: Job) -> JobOut:
    return JobOut(id=job.id, kind=job.kind, label=(job.params or {}).get("label"), state=job.state, book_id=job.book_id, series_id=job.series_id,
                  progress=job.progress, message=job.message, error=job.error, created_at=job.created_at,
                  finished_at=job.finished_at)


@lru_cache(maxsize=1)
def _calibre_version(path: str) -> str | None:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30).stdout
        return out.split("(", 1)[-1].split(")", 1)[0].replace("calibre", "").strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


@router.get("/convert/engines", response_model=Engines)
def convert_engines(_user: User = Depends(current_user)):
    """Which converters the server has. Calibre gives the best results."""
    path = calibre_path()
    return Engines(calibre=path is not None, calibre_version=_calibre_version(path) if path else None)


@router.post("/books/{book_id}/convert", response_model=JobOut, status_code=202)
def convert_book(book_id: int, body: ConvertIn, request: Request, response: Response,
                 user: User = Depends(require_permission("can_download")), db: DbSession = Depends(get_db)):
    """Start converting the book's PDF to EPUB in the background. Watch it at GET /jobs/{id}."""
    book = db.get(Book, book_id)
    if book is None:
        raise not_found("book")
    formats = set(db.scalars(select(BookFile.format).where(BookFile.book_id == book_id)).all())
    if "pdf" not in formats:
        raise ApiError(409, "no_pdf", "This book has no PDF to convert.")
    if "epub" in formats:
        raise ApiError(409, "already_epub", "This book already has an EPUB.")
    if body.engine == "calibre" and not calibre_path():
        raise ApiError(409, "no_calibre", "Calibre is not installed on the server.")
    running = db.scalar(select(Job).where(Job.kind == "convert", Job.book_id == book_id,
                                          Job.state.in_(("queued", "running"))))
    if running is not None:
        response.status_code = 200
        return _out(running)
    job = Job(user_id=user.id, kind="convert", book_id=book_id, params={"to": body.to, "engine": body.engine},
              message="Waiting to start")
    db.add(job)
    db.commit()
    request.app.state.jobs.submit(job.id)
    return _out(job)


@router.get("/jobs", response_model=Page[JobOut])
def list_jobs(state: str | None = None, kind: str | None = None, p: Paging = Depends(paging), user: User = Depends(current_user),
              db: DbSession = Depends(get_db)):
    """Your jobs, newest first. Admins see everyone's."""
    q = select(Job)
    if not user.is_admin:
        q = q.where(Job.user_id == user.id)
    if state:
        q = q.where(Job.state == state)
    if kind:
        q = q.where(Job.kind == kind)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    jobs = db.scalars(q.order_by(Job.id.desc()).offset(p.offset).limit(p.page_size)).all()
    return Page(items=[_out(j) for j in jobs], page=p.page, page_size=p.page_size, total=total)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None or (job.user_id != user.id and not user.is_admin):
        raise not_found("job")
    return _out(job)


def _own_job(db: DbSession, user: User, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None or (job.user_id != user.id and not user.is_admin):
        raise not_found("job")
    return job


def _change(db: DbSession, job: Job, allowed: tuple[str, ...], new_state: str, message: str) -> None:
    if job.state not in allowed:
        raise ApiError(409, "bad_state", f"A {job.state} job can't be {message.lower()}.")
    job.state = new_state
    job.message = message
    if new_state in ("cancelled",):
        job.finished_at = utcnow()
    db.commit()


@router.post("/jobs/{job_id}/pause", response_model=JobOut)
def pause_job(job_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    job = _own_job(db, user, job_id)
    _change(db, job, ("queued", "running"), "paused", "Paused")
    return _out(job)


@router.post("/jobs/{job_id}/resume", response_model=JobOut)
def resume_job(job_id: int, request: Request, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    job = _own_job(db, user, job_id)
    _change(db, job, ("paused",), "queued", "Waiting to start")
    request.app.state.jobs.submit(job.id)
    return _out(job)


@router.post("/jobs/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: int, request: Request, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    job = _own_job(db, user, job_id)
    _change(db, job, ("failed", "cancelled"), "queued", "Waiting to start")
    job.error = None
    job.finished_at = None
    db.commit()
    request.app.state.jobs.submit(job.id)
    return _out(job)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    job = _own_job(db, user, job_id)
    _change(db, job, ("queued", "running", "paused"), "cancelled", "Cancelled")
    return _out(job)


@router.delete("/jobs/finished", status_code=204)
def clear_finished(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Remove your finished, failed and cancelled jobs from the list."""
    q = delete(Job).where(Job.state.in_(("done", "failed", "cancelled")))
    if not user.is_admin:
        q = q.where(Job.user_id == user.id)
    db.execute(q)
    db.commit()
