"""Browse sources, preview a series, add it to the library and download chapters (B1, B3, B4, B5, D1)."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TypeVar
from urllib.parse import quote

import anyio.from_thread
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_admin, require_permission
from ..downloader import add_series, find_linked_series, queue_downloads, sync_chapters
from ..errors import ApiError, not_found
from ..files.comics import MEDIA_TYPES, sniff_image
from ..models import Chapter, ChapterSource, LibraryEntry, Series, SeriesSource, User
from ..models import Source as SourceRow
from ..sources.base import Source, SourceError
from ..sources.registry import ADAPTERS, make_adapter, record_health

router = APIRouter(tags=["sources and downloads"])
T = TypeVar("T")


# ---------- shapes ----------


class SourceOut(BaseModel):
    id: int
    adapter: str
    name: str
    enabled: bool
    position: int
    health: str
    last_error: str | None
    last_error_at: datetime | None
    last_ok_at: datetime | None
    settings: dict | None = None  # admins only


class SourceUpdateIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    enabled: bool | None = None
    position: int | None = None
    settings: dict | None = None


class RemoteSeries(BaseModel):
    remote_id: str
    title: str
    cover_url: str | None
    author: str | None
    status: str | None
    series_id: int | None  # already on the server as this series


class RemotePage(BaseModel):
    items: list[RemoteSeries]
    page: int
    has_next: bool


class RemoteChapter(BaseModel):
    remote_id: str
    number: float
    title: str | None
    language: str
    volume: str | None
    group: str | None
    page_count: int | None
    published_at: datetime | None
    chapter_id: int | None
    downloaded: bool


class RemoteSeriesDetail(BaseModel):
    source_id: int
    remote_id: str
    title: str
    alt_titles: list[str]
    author: str | None
    summary: str | None
    status: str | None
    tags: list[str]
    cover_url: str | None
    url: str | None
    series_id: int | None
    in_library: bool
    chapters: list[RemoteChapter]


class AddIn(BaseModel):
    remote_id: str = Field(min_length=1, max_length=500)


class ReadIn(BaseModel):
    remote_id: str = Field(min_length=1, max_length=500)  # the series
    chapter_remote_id: str = Field(min_length=1, max_length=500)


class ReadOut(BaseModel):
    series_id: int
    chapter_id: int


class AddOut(BaseModel):
    series_id: int
    new_chapters: int


class DownloadIn(BaseModel):
    series_id: int
    chapter_ids: list[int] | None = Field(None, max_length=10_000)
    all_missing: bool = False


class DownloadOut(BaseModel):
    queued: int
    job_ids: list[int]


# ---------- helpers ----------


def _source_or_404(db: DbSession, source_id: int, user: User | None = None) -> SourceRow:
    row = db.get(SourceRow, source_id)
    if row is None:
        raise not_found("source")
    if not row.enabled and not (user and user.is_admin):
        raise ApiError(409, "source_disabled", "This source is turned off.")
    return row


def _call(request: Request, row: SourceRow, fn: Callable[[Source], Awaitable[T]]) -> T:
    """Run an adapter call on the server's event loop, with the shared connection pool,
    and keep track of the source's health."""
    async def run():
        return await fn(make_adapter(row, request.app.state.http))

    session_factory = request.app.state.db.SessionLocal
    try:
        result = anyio.from_thread.run(run)
    except SourceError as e:
        record_health(session_factory, row.id, False, str(e))
        raise ApiError(502, "source_error", str(e)) from e
    if row.fail_count or row.health != "ok":
        record_health(session_factory, row.id, True)
    return result


def _image_url(source_id: int, url: str | None) -> str | None:
    return f"/api/v1/sources/{source_id}/image?url={quote(url, safe='')}" if url else None


def _source_out(row: SourceRow, user: User) -> SourceOut:
    return SourceOut(id=row.id, adapter=row.adapter, name=row.name, enabled=row.enabled, position=row.position,
                     health=row.health, last_error=row.last_error, last_error_at=row.last_error_at,
                     last_ok_at=row.last_ok_at, settings=(row.settings if user.is_admin else None))


def _linked(db: DbSession, source_id: int, remote_ids: list[str]) -> dict[str, int]:
    if not remote_ids:
        return {}
    rows = db.execute(select(SeriesSource.remote_id, SeriesSource.series_id).where(
        SeriesSource.source_id == source_id, SeriesSource.remote_id.in_(remote_ids))).all()
    return dict(rows)


def _remote_page(db: DbSession, row: SourceRow, page_no: int, result) -> RemotePage:
    linked = _linked(db, row.id, [s.remote_id for s in result.items])
    return RemotePage(page=page_no, has_next=result.has_next, items=[
        RemoteSeries(remote_id=s.remote_id, title=s.title, cover_url=_image_url(row.id, s.cover_url),
                     author=s.author, status=s.status, series_id=linked.get(s.remote_id))
        for s in result.items])


# ---------- sources ----------


@router.get("/sources", response_model=list[SourceOut])
def list_sources(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Installed sources in the admin's order. Normal users only see enabled ones."""
    q = select(SourceRow).order_by(SourceRow.position, SourceRow.id)
    if not user.is_admin:
        q = q.where(SourceRow.enabled.is_(True))
    return [_source_out(r, user) for r in db.scalars(q).all()]


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(source_id: int, body: SourceUpdateIn, admin: User = Depends(require_admin),
                  db: DbSession = Depends(get_db)):
    """Turn a source on or off, rename, reorder, or change its settings (admin)."""
    row = _source_or_404(db, source_id, admin)
    if body.name is not None:
        row.name = body.name
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.position is not None:
        row.position = body.position
    if body.settings is not None:
        allowed = ADAPTERS[row.adapter].default_settings if row.adapter in ADAPTERS else {}
        unknown = set(body.settings) - set(allowed)
        if unknown:
            raise ApiError(422, "invalid_input", f"Unknown settings: {', '.join(sorted(unknown))}")
        for key, value in body.settings.items():
            if type(value) is not type(allowed[key]):
                raise ApiError(422, "invalid_input", f"Setting {key} has the wrong type.")
        row.settings = {**(row.settings or {}), **body.settings}
    db.commit()
    return _source_out(row, admin)


@router.post("/sources/{source_id}/check", response_model=SourceOut)
def check_source(source_id: int, request: Request, admin: User = Depends(require_admin),
                 db: DbSession = Depends(get_db)):
    """Test the source right now (admin)."""
    row = _source_or_404(db, source_id, admin)
    result = anyio.from_thread.run(lambda: make_adapter(row, request.app.state.http).health())
    record_health(request.app.state.db.SessionLocal, row.id, result.state == "ok", result.message)
    db.refresh(row)
    if result.state != "ok":
        row.health = "down"
        db.commit()
    return _source_out(row, admin)


@router.get("/sources/{source_id}/popular", response_model=RemotePage)
def popular(source_id: int, request: Request, page: int = Query(1, ge=1, le=500),
            user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    row = _source_or_404(db, source_id, user)
    return _remote_page(db, row, page, _call(request, row, lambda a: a.popular(page)))


@router.get("/sources/{source_id}/latest", response_model=RemotePage)
def latest(source_id: int, request: Request, page: int = Query(1, ge=1, le=500),
           user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    row = _source_or_404(db, source_id, user)
    return _remote_page(db, row, page, _call(request, row, lambda a: a.latest(page)))


@router.get("/sources/{source_id}/search", response_model=RemotePage)
def search(source_id: int, request: Request, q: str = Query(..., min_length=1, max_length=200),
           page: int = Query(1, ge=1, le=500), user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    row = _source_or_404(db, source_id, user)
    return _remote_page(db, row, page, _call(request, row, lambda a: a.search(q, page)))


@router.get("/sources/{source_id}/series", response_model=RemoteSeriesDetail)
def preview_series(source_id: int, request: Request, remote_id: str = Query(..., min_length=1, max_length=500),
                   user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """A series as the source shows it, with its chapter list, before anything is added (B3)."""
    row = _source_or_404(db, source_id, user)

    async def both(a: Source):
        return await a.series(remote_id), await a.chapters(remote_id)

    detail, chapters = _call(request, row, both)
    series = find_linked_series(db, row.id, remote_id)
    local: dict[str, Chapter] = {}
    if series:
        rows = db.execute(select(ChapterSource.remote_id, Chapter).join(Chapter, Chapter.id == ChapterSource.chapter_id)
                          .where(ChapterSource.source_id == row.id, Chapter.series_id == series.id)).all()
        local = {rid: ch for rid, ch in rows}
    in_library = bool(series and db.scalar(select(LibraryEntry.id).where(
        LibraryEntry.user_id == user.id, LibraryEntry.series_id == series.id)))
    return RemoteSeriesDetail(
        source_id=row.id, remote_id=detail.remote_id, title=detail.title, alt_titles=detail.alt_titles,
        author=detail.author, summary=detail.summary, status=detail.status, tags=detail.tags,
        cover_url=_image_url(row.id, detail.cover_url), url=detail.url,
        series_id=series.id if series else None, in_library=in_library,
        chapters=[RemoteChapter(
            remote_id=c.remote_id, number=c.number, title=c.title, language=c.language, volume=c.volume,
            group=c.group, page_count=c.page_count, published_at=c.published_at,
            chapter_id=local[c.remote_id].id if c.remote_id in local else None,
            downloaded=bool(c.remote_id in local and local[c.remote_id].file_path),
        ) for c in chapters],
    )


@router.get("/sources/{source_id}/image")
def source_image(source_id: int, request: Request, url: str = Query(..., max_length=2000),
                 _user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Covers from the source, fetched by the server so browsers only ever talk to Honkura."""
    row = _source_or_404(db, source_id, _user)
    adapter = make_adapter(row, request.app.state.http)
    if not adapter.allows_image(url):
        raise ApiError(400, "bad_image_url", "That image address is not allowed for this source.")
    data = anyio.from_thread.run(lambda: adapter.fetch_cover(url))
    ext = sniff_image(data) if data else None
    if ext is None:
        raise not_found("image")
    return Response(data, media_type=MEDIA_TYPES[ext], headers={"Cache-Control": "private, max-age=86400"})


@router.post("/sources/{source_id}/add", response_model=AddOut)
def add_from_source(source_id: int, body: AddIn, request: Request, user: User = Depends(current_user),
                    db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Add a series from a source to your library (its chapter list too, but no downloads yet)."""
    row = _source_or_404(db, source_id, user)

    async def fetch(a: Source):
        detail = await a.series(body.remote_id)
        chapters = await a.chapters(body.remote_id)
        cover = await a.fetch_cover(detail.cover_url.replace(".512.jpg", "")) if detail.cover_url else None
        return detail, chapters, cover

    detail, chapters, cover = _call(request, row, fetch)
    before = db.scalar(select(SeriesSource.series_id).where(SeriesSource.source_id == row.id,
                                                            SeriesSource.remote_id == body.remote_id))
    count_before = 0
    if before:
        count_before = len(db.scalars(select(Chapter.id).where(Chapter.series_id == before)).all())
    series = add_series(db, settings, row, detail, chapters, cover, user)
    count_after = len(db.scalars(select(Chapter.id).where(Chapter.series_id == series.id)).all())
    return AddOut(series_id=series.id, new_chapters=count_after - count_before)


@router.post("/sources/{source_id}/read", response_model=ReadOut)
def read_from_source(source_id: int, body: ReadIn, request: Request, user: User = Depends(current_user),
                     db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Read a chapter from a source's preview page without adding the series to your library
    and without downloading anything. The series is only recorded so reading progress has somewhere to live."""
    row = _source_or_404(db, source_id, user)

    def find() -> ReadOut | None:
        hit = db.execute(select(Chapter.series_id, Chapter.id).join(ChapterSource, ChapterSource.chapter_id == Chapter.id)
                         .where(ChapterSource.source_id == row.id, ChapterSource.remote_id == body.chapter_remote_id)).first()
        return ReadOut(series_id=hit[0], chapter_id=hit[1]) if hit else None

    known = find()
    if known:
        return known

    async def fetch(a: Source):
        detail = await a.series(body.remote_id)
        chapters = await a.chapters(body.remote_id)
        cover = await a.fetch_cover(detail.cover_url.replace(".512.jpg", "")) if detail.cover_url else None
        return detail, chapters, cover

    detail, chapters, cover = _call(request, row, fetch)
    add_series(db, settings, row, detail, chapters, cover, user, library=False)
    found = find()
    if found is None:
        raise ApiError(404, "not_found", "The source no longer lists that chapter.")
    return found


@router.post("/series/{series_id}/refresh", response_model=AddOut)
def refresh_series(series_id: int, request: Request, user: User = Depends(current_user),
                   db: DbSession = Depends(get_db)):
    """Ask the series' sources for new chapters."""
    series = db.get(Series, series_id)
    if series is None:
        raise not_found("series")
    links = db.scalars(select(SeriesSource).where(SeriesSource.series_id == series_id)
                       .order_by(SeriesSource.priority)).all()
    if not links:
        raise ApiError(409, "no_source", "This series isn't linked to a source (it was uploaded by hand).")
    new = 0
    errors = []
    for link in links:
        row = db.get(SourceRow, link.source_id)
        if row is None or not row.enabled:
            continue
        try:
            chapters = _call(request, row, lambda a, rid=link.remote_id: a.chapters(rid))
        except ApiError as e:
            errors.append(f"{row.name}: {e.message}")
            continue
        new += sync_chapters(db, series, row.id, chapters)
    db.commit()
    if errors and not new:
        raise ApiError(502, "source_error", "; ".join(errors))
    return AddOut(series_id=series.id, new_chapters=new)


@router.post("/downloads", response_model=DownloadOut, status_code=202)
def download(body: DownloadIn, request: Request, user: User = Depends(require_permission("can_download")),
             db: DbSession = Depends(get_db)):
    """Queue chapters for download: the chosen ones, or every one that is not on the server yet."""
    series = db.get(Series, body.series_id)
    if series is None:
        raise not_found("series")
    q = select(Chapter).where(Chapter.series_id == series.id, Chapter.file_path.is_(None)).order_by(Chapter.number)
    if body.chapter_ids is not None and not body.all_missing:
        q = q.where(Chapter.id.in_(body.chapter_ids))
    elif not body.all_missing:
        raise ApiError(422, "invalid_input", "Choose chapters (chapter_ids) or all_missing.")
    jobs = queue_downloads(db, user, series, list(db.scalars(q).all()), request.app.state.jobs)
    return DownloadOut(queued=len(jobs), job_ids=[j.id for j in jobs])
