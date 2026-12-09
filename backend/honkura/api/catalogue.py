"""Follow series, new-chapter checks, search every source at once, and fallback sources
(B2, B4, D3, D4), plus the server settings page."""

import asyncio

import anyio.from_thread
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .. import appsettings
from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_admin
from ..downloader import sync_chapters
from ..errors import ApiError, not_found
from ..models import LibraryEntry, Series, SeriesSource, User, utcnow
from ..models import Source as SourceRow
from ..sources.base import SourceError
from ..sources import suwayomi
from ..sources.registry import make_adapter, record_health
from .sources import RemoteSeries, _call, _image_url, _linked, _source_or_404

router = APIRouter(tags=["follow, search and fallbacks"])

SEARCH_TIMEOUT = 25  # seconds; a slow source must not hold up the others


# ---------- follow ----------


class FollowIn(BaseModel):
    follow: bool


class FollowOut(BaseModel):
    follow: bool
    in_library: bool


@router.put("/series/{series_id}/follow", response_model=FollowOut)
def follow_series(series_id: int, body: FollowIn, user: User = Depends(current_user),
                  db: DbSession = Depends(get_db)):
    """Follow a series: new chapters are found on a timer and downloaded for you.
    Following adds the series to your library."""
    if db.get(Series, series_id) is None:
        raise not_found("series")
    entry = db.scalar(select(LibraryEntry).where(LibraryEntry.user_id == user.id,
                                                 LibraryEntry.series_id == series_id))
    if entry is None:
        if not body.follow:
            return FollowOut(follow=False, in_library=False)
        entry = LibraryEntry(user_id=user.id, series_id=series_id)
        db.add(entry)
    entry.follow_new_chapters = body.follow
    db.commit()
    return FollowOut(follow=entry.follow_new_chapters, in_library=True)


class CheckStatus(BaseModel):
    interval_hours: float
    running: bool
    followed: int  # series you follow


@router.get("/follow/status", response_model=CheckStatus)
def follow_status(request: Request, user: User = Depends(current_user), db: DbSession = Depends(get_db),
                  settings: Settings = Depends(get_settings)):
    followed = db.scalar(select(func.count()).select_from(LibraryEntry).where(
        LibraryEntry.user_id == user.id, LibraryEntry.follow_new_chapters.is_(True))) or 0
    return CheckStatus(interval_hours=appsettings.get(db, settings, "check_interval_hours"),
                       running=request.app.state.follow.running, followed=followed)


@router.post("/follow/check", status_code=202)
def check_now(request: Request, _user: User = Depends(current_user)):
    """Check every followed series for new chapters now, in the background."""
    request.app.state.follow.check_now()
    return {"started": True}


# ---------- server settings (admin) ----------


class SuwayomiSettings(BaseModel):
    url: str
    username: str
    password_set: bool


class ProwlarrSettings(BaseModel):
    url: str
    api_key_set: bool


class QbitSettings(BaseModel):
    url: str
    username: str
    password_set: bool
    engine: str
    category: str
    save_path: str
    path_from: str
    path_to: str
    only_book_files: bool
    remove_after_import: bool


class ServerSettings(BaseModel):
    check_interval_hours: float
    suwayomi: SuwayomiSettings
    prowlarr: ProwlarrSettings
    qbittorrent: QbitSettings


class SuwayomiIn(BaseModel):
    url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=200)
    password: str | None = Field(None, max_length=500)  # empty string clears it


class ProwlarrIn(BaseModel):
    url: str | None = Field(None, max_length=500)
    api_key: str | None = Field(None, max_length=200)  # empty string clears it


class QbitIn(BaseModel):
    engine: str | None = Field(None, pattern="^(transmission|qbittorrent)$")
    url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=200)
    password: str | None = Field(None, max_length=500)
    category: str | None = Field(None, max_length=100)
    save_path: str | None = Field(None, max_length=1000)
    path_from: str | None = Field(None, max_length=1000)
    path_to: str | None = Field(None, max_length=1000)
    only_book_files: bool | None = None
    remove_after_import: bool | None = None


class ServerSettingsIn(BaseModel):
    check_interval_hours: float | None = Field(None, ge=0, le=24 * 7)
    suwayomi: SuwayomiIn | None = None
    prowlarr: ProwlarrIn | None = None
    qbittorrent: QbitIn | None = None


def _server_settings(db: DbSession, settings: Settings) -> ServerSettings:
    sw = appsettings.get(db, settings, "suwayomi")
    pr = appsettings.get(db, settings, "prowlarr")
    qb = appsettings.get(db, settings, "qbittorrent")
    return ServerSettings(
        check_interval_hours=appsettings.get(db, settings, "check_interval_hours"),
        suwayomi=SuwayomiSettings(url=sw["url"], username=sw["username"], password_set=bool(sw["password"])),
        prowlarr=ProwlarrSettings(url=pr["url"], api_key_set=bool(pr["api_key"])),
        qbittorrent=QbitSettings(**{k: v for k, v in qb.items() if k != "password"}, password_set=bool(qb["password"])))


@router.get("/settings/server", response_model=ServerSettings)
def get_server_settings(_admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
                        settings: Settings = Depends(get_settings)):
    """Server-wide settings. The Suwayomi password is never sent back."""
    return _server_settings(db, settings)


@router.patch("/settings/server", response_model=ServerSettings)
def update_server_settings(body: ServerSettingsIn, _admin: User = Depends(require_admin),
                           db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    if body.check_interval_hours is not None:
        if 0 < body.check_interval_hours < 0.25:
            raise ApiError(422, "invalid_input", "Check at most every 15 minutes, to be kind to sources.")
        appsettings.put(db, "check_interval_hours", body.check_interval_hours)
    if body.suwayomi is not None:
        sw = appsettings.get(db, settings, "suwayomi")
        changes = body.suwayomi.model_dump(exclude_none=True)
        if "url" in changes:
            url = changes["url"].strip().rstrip("/")
            if url and not url.startswith(("http://", "https://")):
                raise ApiError(422, "invalid_input", "The Suwayomi address must start with http:// or https://.")
            changes["url"] = url
        appsettings.put(db, "suwayomi", {**sw, **changes})
    for key, model in (("prowlarr", body.prowlarr), ("qbittorrent", body.qbittorrent)):
        if model is None:
            continue
        changes = model.model_dump(exclude_none=True)
        if "url" in changes:
            url = changes["url"].strip().rstrip("/")
            if url and not url.startswith(("http://", "https://")):
                raise ApiError(422, "invalid_input", "The address must start with http:// or https://.")
            changes["url"] = url
        appsettings.put(db, key, {**appsettings.get(db, settings, key), **changes})
    db.commit()
    suwayomi.configure_from_settings(db, settings)
    return _server_settings(db, settings)


# ---------- search all sources (B2) ----------


class SourceResults(BaseModel):
    source_id: int
    name: str
    items: list[RemoteSeries]
    error: str | None


@router.get("/search", response_model=list[SourceResults])
def search_all(request: Request, q: str = Query(..., min_length=1, max_length=200),
               user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Search every enabled source at once. Results are grouped by source, in the admin's order;
    a source that fails shows its error instead of results."""
    rows = db.scalars(select(SourceRow).where(SourceRow.enabled.is_(True))
                      .order_by(SourceRow.position, SourceRow.id)).all()

    async def one(row: SourceRow):
        try:
            page = await asyncio.wait_for(make_adapter(row, request.app.state.http).search(q, 1), SEARCH_TIMEOUT)
            return row, page, None
        except SourceError as e:
            return row, None, str(e)
        except TimeoutError:
            return row, None, "The source took too long to answer."
        except ApiError as e:
            return row, None, e.message

    async def run():
        return await asyncio.gather(*(one(r) for r in rows))

    out = []
    session_factory = request.app.state.db.SessionLocal
    for row, page, error in anyio.from_thread.run(run):
        if error is not None:
            record_health(session_factory, row.id, False, error)
            out.append(SourceResults(source_id=row.id, name=row.name, items=[], error=error))
            continue
        if row.fail_count or row.health != "ok":
            record_health(session_factory, row.id, True)
        linked = _linked(db, row.id, [s.remote_id for s in page.items])
        out.append(SourceResults(source_id=row.id, name=row.name, error=None, items=[
            RemoteSeries(remote_id=s.remote_id, title=s.title, cover_url=_image_url(row.id, s.cover_url),
                         author=s.author, status=s.status, series_id=linked.get(s.remote_id))
            for s in page.items]))
    return out


# ---------- fallback sources (D4) ----------


class LinkIn(BaseModel):
    source_id: int
    remote_id: str = Field(min_length=1, max_length=500)


class LinkOut(BaseModel):
    source_id: int
    name: str
    remote_id: str
    priority: int
    new_chapters: int = 0


class OrderIn(BaseModel):
    source_ids: list[int] = Field(max_length=200)


@router.post("/series/{series_id}/sources", response_model=LinkOut, status_code=201)
def link_source(series_id: int, body: LinkIn, request: Request, user: User = Depends(current_user),
                db: DbSession = Depends(get_db)):
    """Link the series to another source as a fallback: its chapters are added, so a chapter
    that fails on the first source can be tried there."""
    series = db.get(Series, series_id)
    if series is None:
        raise not_found("series")
    row = _source_or_404(db, body.source_id, user)
    taken = db.scalar(select(SeriesSource).where(SeriesSource.source_id == row.id,
                                                 SeriesSource.remote_id == body.remote_id))
    if taken is not None and taken.series_id != series_id:
        other = db.get(Series, taken.series_id)
        raise ApiError(409, "linked_elsewhere",
                       f"That title on {row.name} is already linked to {other.title if other else 'another series'}.")
    if db.scalar(select(SeriesSource.id).where(SeriesSource.series_id == series_id,
                                               SeriesSource.source_id == row.id)) and taken is None:
        raise ApiError(409, "already_linked", f"This series is already linked to {row.name}. Unlink it first.")

    chapters = _call(request, row, lambda a: a.chapters(body.remote_id))
    link = taken
    if link is None:
        priority = db.scalar(select(func.count()).select_from(SeriesSource)
                             .where(SeriesSource.series_id == series_id)) or 0
        link = SeriesSource(series_id=series_id, source_id=row.id, remote_id=body.remote_id, priority=priority,
                            last_checked_at=utcnow())
        db.add(link)
        db.flush()
    new = sync_chapters(db, series, row.id, chapters)
    db.commit()
    return LinkOut(source_id=row.id, name=row.name, remote_id=link.remote_id, priority=link.priority,
                   new_chapters=new)


@router.delete("/series/{series_id}/sources/{source_id}", status_code=204)
def unlink_source(series_id: int, source_id: int, _user: User = Depends(current_user),
                  db: DbSession = Depends(get_db)):
    """Stop using a source for this series. Chapters already on the server stay."""
    from ..models import Chapter, ChapterSource
    link = db.scalar(select(SeriesSource).where(SeriesSource.series_id == series_id,
                                                SeriesSource.source_id == source_id))
    if link is None:
        raise not_found("source link")
    chapter_ids = select(Chapter.id).where(Chapter.series_id == series_id)
    for cs in db.scalars(select(ChapterSource).where(ChapterSource.source_id == source_id,
                                                     ChapterSource.chapter_id.in_(chapter_ids))).all():
        db.delete(cs)
    db.delete(link)
    db.flush()
    # Chapters nobody has a copy of and no source offers any more are just clutter.
    for chapter in db.scalars(select(Chapter).where(Chapter.series_id == series_id, Chapter.file_path.is_(None),
                                                    ~Chapter.id.in_(select(ChapterSource.chapter_id)))).all():
        db.delete(chapter)
    for i, rest in enumerate(db.scalars(select(SeriesSource).where(SeriesSource.series_id == series_id)
                                        .order_by(SeriesSource.priority)).all()):
        rest.priority = i
    db.commit()


@router.put("/series/{series_id}/sources/order", response_model=list[LinkOut])
def order_sources(series_id: int, body: OrderIn, _user: User = Depends(current_user),
                  db: DbSession = Depends(get_db)):
    """Which source to download from first. The first one is used; the others are fallbacks."""
    links = {link.source_id: link for link in db.scalars(
        select(SeriesSource).where(SeriesSource.series_id == series_id)).all()}
    if set(body.source_ids) != set(links) or len(body.source_ids) != len(links):
        raise ApiError(422, "invalid_input", "List each of the series' sources once.")
    for i, sid in enumerate(body.source_ids):
        links[sid].priority = i
    db.commit()
    names = dict(db.execute(select(SourceRow.id, SourceRow.name).where(SourceRow.id.in_(body.source_ids))).all())
    return [LinkOut(source_id=sid, name=names.get(sid, "?"), remote_id=links[sid].remote_id, priority=i)
            for i, sid in enumerate(body.source_ids)]

