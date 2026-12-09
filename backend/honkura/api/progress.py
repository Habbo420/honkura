"""Reading position per user and device, resumed on any device (R4).

Each device keeps its own row. 'latest' is the newest row across devices, which is
where any device should resume. A save with an older timestamp than the stored one
is ignored (last write wins), so a phone that was offline can't jump you backwards.
"""

from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..deps import current_user, get_db
from ..errors import ApiError, not_found
from ..models import Book, Chapter, Progress, Series, User, utcnow
from ..schemas import ProgressIn, ProgressOut, ProgressState

router = APIRouter(prefix="/progress", tags=["progress"])


def _state(db: DbSession, user: User, series_id=None, book_id=None) -> ProgressState:
    col = Progress.series_id if series_id else Progress.book_id
    rows = db.scalars(select(Progress).where(Progress.user_id == user.id, col == (series_id or book_id))
                      .order_by(Progress.updated_at.desc())).all()
    devices = [ProgressOut(device=r.device, chapter_id=r.chapter_id, page=r.page, cfi=r.cfi,
                           percent=r.percent, updated_at=r.updated_at) for r in rows]
    return ProgressState(latest=devices[0] if devices else None, devices=devices)


def _save(db: DbSession, user: User, body: ProgressIn, series_id=None, book_id=None) -> ProgressState:
    now = utcnow()
    when = body.updated_at or now
    if when.tzinfo is None:
        raise ApiError(422, "invalid_input", "updated_at needs a timezone, for example 2026-01-01T12:00:00Z.")
    when = min(when, now + timedelta(minutes=1))  # a device clock in the future can't win forever

    col = Progress.series_id if series_id else Progress.book_id
    row = db.scalar(select(Progress).where(Progress.user_id == user.id, col == (series_id or book_id),
                                           Progress.device == body.device))
    if row is None:
        row = Progress(user_id=user.id, series_id=series_id, book_id=book_id, device=body.device)
        db.add(row)
    elif row.updated_at > when:
        return _state(db, user, series_id, book_id)  # stale save, keep the newer one

    row.chapter_id = body.chapter_id
    row.page = body.page
    row.cfi = body.cfi
    row.percent = body.percent
    row.updated_at = when
    db.commit()
    return _state(db, user, series_id, book_id)


@router.get("/series/{series_id}", response_model=ProgressState)
def get_series_progress(series_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if db.get(Series, series_id) is None:
        raise not_found("series")
    return _state(db, user, series_id=series_id)


@router.put("/series/{series_id}", response_model=ProgressState)
def save_series_progress(series_id: int, body: ProgressIn, user: User = Depends(current_user),
                         db: DbSession = Depends(get_db)):
    if db.get(Series, series_id) is None:
        raise not_found("series")
    if body.chapter_id is None:
        raise ApiError(422, "invalid_input", "chapter_id is required for manga progress.")
    chapter = db.get(Chapter, body.chapter_id)
    if chapter is None or chapter.series_id != series_id:
        raise ApiError(422, "invalid_input", "That chapter is not part of this series.")
    return _save(db, user, body, series_id=series_id)


@router.get("/books/{book_id}", response_model=ProgressState)
def get_book_progress(book_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if db.get(Book, book_id) is None:
        raise not_found("book")
    return _state(db, user, book_id=book_id)


@router.put("/books/{book_id}", response_model=ProgressState)
def save_book_progress(book_id: int, body: ProgressIn, user: User = Depends(current_user),
                       db: DbSession = Depends(get_db)):
    if db.get(Book, book_id) is None:
        raise not_found("book")
    body.chapter_id = None
    return _save(db, user, body, book_id=book_id)
