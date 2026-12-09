"""Series page, chapter list, read marks and the manga page images (L3, L7, R1, R2)."""

import shutil
import zipfile
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session as DbSession

from .. import catalog
from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_admin
from ..errors import ApiError, not_found
from ..files.comics import MEDIA_TYPES, list_pages
from ..models import Chapter, ChapterRead, ChapterSource, Job, LibraryEntry, Progress, Series, SeriesSource, Source, User
from ..schemas import ChapterDetail, ChapterOut, PageList, ReadMarkIn, SeriesOut, SeriesUpdateIn
from ..storage import data_path

router = APIRouter(tags=["series and chapters"])

IMAGE_CACHE = "private, max-age=604800"  # a week; imported files never change


def _series_or_404(db: DbSession, series_id: int) -> Series:
    series = db.get(Series, series_id)
    if series is None:
        raise not_found("series")
    return series


def _chapter_or_404(db: DbSession, chapter_id: int) -> Chapter:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None:
        raise not_found("chapter")
    return chapter


def series_out(db: DbSession, series: Series, user: User) -> SeriesOut:
    entry = db.scalar(select(LibraryEntry).where(LibraryEntry.user_id == user.id,
                                                 LibraryEntry.series_id == series.id))
    total = catalog.chapter_counts(db, [series.id]).get(series.id, 0)
    read = catalog.read_counts(db, user.id, [series.id]).get(series.id, 0)
    return SeriesOut(
        id=series.id, title=series.title, alt_titles=series.alt_titles or [], author=series.author,
        summary=series.summary, status=series.status, language=series.language, tags=series.tags or [],
        cover_url=catalog.cover_url("series", series), chapter_count=total, unread_count=max(0, total - read),
        in_library=entry is not None, follow_new_chapters=bool(entry and entry.follow_new_chapters),
        sources=[{"source_id": sid, "name": name, "remote_id": rid} for sid, name, rid in db.execute(
            select(Source.id, Source.name, SeriesSource.remote_id).join(Source, Source.id == SeriesSource.source_id)
            .where(SeriesSource.series_id == series.id).order_by(SeriesSource.priority)).all()],
        created_at=series.created_at, updated_at=series.updated_at,
    )


def _chapter_rows(db: DbSession, user: User, chapters: list[Chapter]) -> list[ChapterOut]:
    ids = [c.id for c in chapters]
    read = set(db.scalars(select(ChapterRead.chapter_id).where(
        ChapterRead.user_id == user.id, ChapterRead.chapter_id.in_(ids))).all())
    # Last page per chapter, from the newest progress row that points at it.
    last_page: dict[int, tuple] = {}
    for chapter_id, page, updated in db.execute(
        select(Progress.chapter_id, Progress.page, Progress.updated_at)
        .where(Progress.user_id == user.id, Progress.chapter_id.in_(ids))
    ).all():
        if chapter_id not in last_page or updated > last_page[chapter_id][1]:
            last_page[chapter_id] = (page, updated)
    groups: dict[int, str | None] = {}
    for chapter_id, group in db.execute(select(ChapterSource.chapter_id, ChapterSource.group_name)
                                        .where(ChapterSource.chapter_id.in_(ids))).all():
        groups.setdefault(chapter_id, group)
    states: dict[int, str] = {}
    series_ids = {c.series_id for c in chapters}
    for chapter_id, state in db.execute(
        select(Job.params["chapter_id"].as_integer(), Job.state)
        .where(Job.kind == "download", Job.series_id.in_(series_ids)).order_by(Job.id)
    ).all():
        states[chapter_id] = state  # newest job wins
    return [ChapterOut(
        id=c.id, series_id=c.series_id, number=c.number, title=c.title, language=c.language,
        page_count=c.page_count, size=c.size, downloaded=c.file_path is not None,
        downloaded_at=c.downloaded_at, read=c.id in read, last_page=last_page.get(c.id, (None,))[0],
        downloadable=c.id in groups, group=groups.get(c.id),
        download_state=(states.get(c.id) if not c.file_path and states.get(c.id) in
                        ("queued", "running", "paused", "failed") else None),
    ) for c in chapters]


def _sorted_chapters(db: DbSession, series_id: int) -> list[Chapter]:
    return list(db.scalars(select(Chapter).where(Chapter.series_id == series_id)
                           .order_by(Chapter.number, Chapter.language)).all())


# ---------- series ----------


@router.get("/series/{series_id}", response_model=SeriesOut)
def get_series(series_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    return series_out(db, _series_or_404(db, series_id), user)


@router.get("/series/{series_id}/chapters", response_model=list[ChapterOut])
def list_chapters(series_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    _series_or_404(db, series_id)
    return _chapter_rows(db, user, _sorted_chapters(db, series_id))


@router.patch("/series/{series_id}", response_model=SeriesOut)
def update_series(series_id: int, body: SeriesUpdateIn, admin: User = Depends(require_admin),
                  db: DbSession = Depends(get_db)):
    """Edit metadata (admin, because series are shared by everyone)."""
    series = _series_or_404(db, series_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "title" and not value:
            continue
        setattr(series, field, value)
    db.commit()
    return series_out(db, series, admin)


@router.delete("/series/{series_id}", status_code=204)
def delete_series(series_id: int, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
                  settings: Settings = Depends(get_settings)):
    """Delete a series and its files from the server, for everyone (admin)."""
    series = _series_or_404(db, series_id)
    folder = data_path(settings, series.folder_path)
    db.delete(series)
    db.commit()
    if folder != settings.data_dir.resolve() and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


@router.get("/series/{series_id}/cover")
def series_cover(series_id: int, _user: User = Depends(current_user), db: DbSession = Depends(get_db),
                 settings: Settings = Depends(get_settings)):
    series = _series_or_404(db, series_id)
    if not series.cover_path:
        raise not_found("cover")
    return FileResponse(data_path(settings, series.cover_path), media_type="image/jpeg",
                        headers={"Cache-Control": IMAGE_CACHE})


# ---------- chapters ----------


@router.get("/chapters/{chapter_id}", response_model=ChapterDetail)
def get_chapter(chapter_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """One chapter plus the previous and next readable chapters (for the next-chapter jump)."""
    chapter = _chapter_or_404(db, chapter_id)
    series = db.get(Series, chapter.series_id)
    readable = [c for c in _sorted_chapters(db, chapter.series_id) if c.file_path]
    same_lang = [c for c in readable if c.language == chapter.language]
    before = [c for c in same_lang if c.number < chapter.number]
    after = [c for c in same_lang if c.number > chapter.number]
    row = _chapter_rows(db, user, [chapter])[0]
    return ChapterDetail(**row.model_dump(), series_title=series.title,
                         prev_id=before[-1].id if before else None, next_id=after[0].id if after else None)


@router.post("/chapters/read", status_code=204)
def mark_read(body: ReadMarkIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Mark chapters read or unread for yourself."""
    ids = set(db.scalars(select(Chapter.id).where(Chapter.id.in_(body.chapter_ids))).all())
    if body.read:
        if ids:
            db.execute(insert(ChapterRead).values([{"user_id": user.id, "chapter_id": i} for i in ids])
                       .on_conflict_do_nothing())
    else:
        db.execute(delete(ChapterRead).where(ChapterRead.user_id == user.id, ChapterRead.chapter_id.in_(ids)))
    db.commit()


@router.delete("/chapters/{chapter_id}", status_code=204)
def delete_chapter(chapter_id: int, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
                   settings: Settings = Depends(get_settings)):
    chapter = _chapter_or_404(db, chapter_id)
    path = data_path(settings, chapter.file_path) if chapter.file_path else None
    db.delete(chapter)
    db.commit()
    if path:
        path.unlink(missing_ok=True)


@lru_cache(maxsize=256)
def _page_names(path: str, mtime: float) -> tuple[str, ...]:
    return tuple(list_pages(Path(path)))


def _pages_for(chapter: Chapter, settings: Settings) -> tuple[Path, tuple[str, ...]]:
    if not chapter.file_path:
        raise ApiError(409, "not_downloaded", "This chapter's file is not on the server.")
    path = data_path(settings, chapter.file_path)
    try:
        return path, _page_names(str(path), path.stat().st_mtime)
    except (OSError, zipfile.BadZipFile) as e:
        raise ApiError(500, "file_broken", "The chapter file is missing or damaged.") from e


@router.get("/chapters/{chapter_id}/pages", response_model=PageList)
def chapter_pages(chapter_id: int, _user: User = Depends(current_user), db: DbSession = Depends(get_db),
                  settings: Settings = Depends(get_settings)):
    chapter = _chapter_or_404(db, chapter_id)
    _path, names = _pages_for(chapter, settings)
    return PageList(chapter_id=chapter.id, count=len(names),
                    urls=[f"/api/v1/chapters/{chapter.id}/pages/{n}" for n in range(1, len(names) + 1)])


@router.get("/chapters/{chapter_id}/pages/{n}")
def chapter_page(chapter_id: int, n: int, _user: User = Depends(current_user), db: DbSession = Depends(get_db),
                 settings: Settings = Depends(get_settings)):
    """One page image (1 = first page), read straight out of the CBZ."""
    chapter = _chapter_or_404(db, chapter_id)
    path, names = _pages_for(chapter, settings)
    if not 1 <= n <= len(names):
        raise not_found("page")
    name = names[n - 1]
    with zipfile.ZipFile(path) as zf:
        data = zf.read(name)
    media = MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")
    return Response(data, media_type=media, headers={"Cache-Control": IMAGE_CACHE})
