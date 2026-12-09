"""Torrent search and sending (T1, T2). Prowlarr's links never leave the server."""

import asyncio

from urllib.parse import parse_qs, unquote_plus

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from .. import torrents
from ..config import Settings
from ..deps import get_db, get_settings, require_admin, require_permission
from ..errors import ApiError
from ..models import Job, User

router = APIRouter(tags=["torrents"])


def _fail(e: torrents.TorrentError) -> ApiError:
    return ApiError(502, "torrent_service", str(e))


class ServiceStatus(BaseModel):
    configured: bool
    reachable: bool
    version: str | None = None
    error: str | None = None


class TorrentStatus(BaseModel):
    prowlarr: ServiceStatus
    qbittorrent: ServiceStatus


@router.get("/torrents/status", response_model=TorrentStatus)
async def torrent_status(request: Request, _admin: User = Depends(require_admin),
                         db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Is Prowlarr / qBittorrent set up and answering? (Settings → Torrents, test button.)"""
    pconf, qconf = torrents.prowlarr_settings(db, settings), torrents.qbit_settings(db, settings)
    p, q = await torrents.status(request.app.state.http, pconf, qconf)
    return TorrentStatus(prowlarr=ServiceStatus(**p.dict()), qbittorrent=ServiceStatus(**q.dict()))


class Availability(BaseModel):
    enabled: bool  # the download engine (qBittorrent) is set up and this user may use it: magnet links and .torrent files
    search: bool = False  # Prowlarr is set up as well: searching indexers


@router.get("/torrents/available", response_model=Availability)
def available(user: User = Depends(require_permission("can_torrent")), db: DbSession = Depends(get_db),
              settings: Settings = Depends(get_settings)):
    p, q = torrents.prowlarr_settings(db, settings), torrents.qbit_settings(db, settings)
    return Availability(enabled=bool(q["url"]), search=bool(p["url"] and p["api_key"] and q["url"]))


class ReleaseOut(BaseModel):
    token: str
    title: str
    size: int
    seeders: int | None
    leechers: int | None
    indexer: str
    published: str | None
    categories: list[str]


@router.get("/torrents/search", response_model=list[ReleaseOut])
async def search(request: Request, q: str = Query(..., min_length=2, max_length=200),
                 category: str = Query("ebooks"), _user: User = Depends(require_permission("can_torrent")),
                 db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Search every indexer in Prowlarr. Results are sorted by seeders."""
    if category not in torrents.CATEGORIES:
        raise ApiError(422, "invalid_input", "Unknown category.")
    pconf = torrents.prowlarr_settings(db, settings)
    try:
        found = await torrents.Prowlarr(request.app.state.http, pconf).search(q, torrents.CATEGORIES[category])
    except torrents.TorrentError as e:
        raise _fail(e) from e
    return [ReleaseOut(token=torrents.remember(r), title=r.title, size=r.size, seeders=r.seeders,
                       leechers=r.leechers, indexer=r.indexer, published=r.published, categories=r.categories)
            for r in found]


class SendIn(BaseModel):
    token: str


class SendOut(BaseModel):
    job_id: int


@router.post("/torrents", response_model=SendOut, status_code=201)
async def send(body: SendIn, request: Request, user: User = Depends(require_permission("can_torrent")),
               db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Send a search result to qBittorrent and follow it in the download queue."""
    release = torrents.recall(body.token)
    if release is None:
        raise ApiError(404, "expired", "That search result has expired. Search again.")
    pconf, qconf = torrents.prowlarr_settings(db, settings), torrents.qbit_settings(db, settings)
    try:
        h = await torrents.send(request.app.state.http, pconf, qconf, release)
    except torrents.TorrentError as e:
        raise _fail(e) from e
    job = Job(user_id=user.id, kind="torrent", message="Sent to the download program",
              params={"hash": h, "label": release.title, "size": release.size, "indexer": release.indexer})
    db.add(job)
    db.commit()
    request.app.state.jobs.submit(job.id)
    return SendOut(job_id=job.id)


def _start(db: DbSession, request: Request, user: User, h: str, label: str, size: int = 0, indexer: str = "") -> int:
    job = Job(user_id=user.id, kind="torrent", message="Sent to the download program",
              params={"hash": h, "label": label, "size": size, "indexer": indexer})
    db.add(job)
    db.commit()
    request.app.state.jobs.submit(job.id)
    return job.id


class MagnetIn(BaseModel):
    magnet: str


@router.post("/torrents/magnet", response_model=SendOut, status_code=201)
async def send_magnet(body: MagnetIn, request: Request, user: User = Depends(require_permission("can_torrent")),
                      db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Paste a magnet link: no search needed."""
    link = body.magnet.strip()
    if not link.startswith("magnet:?") or len(link) > 8000:
        raise ApiError(422, "invalid_input", "That is not a magnet link. It starts with magnet:?xt=")
    try:
        expected = torrents.magnet_hash(link)
        h = await torrents.engine(request.app.state.http, torrents.qbit_settings(db, settings)).add("magnet", link)
    except torrents.TorrentError as e:
        raise _fail(e) from e
    names = parse_qs(link[len("magnet:?"):]).get("dn")
    return SendOut(job_id=_start(db, request, user, h or expected, unquote_plus(names[0]) if names else f"Magnet {expected[:8]}"))


@router.post("/torrents/file", response_model=SendOut, status_code=201)
async def send_torrent_file(request: Request, file: UploadFile = File(...),
                            user: User = Depends(require_permission("can_torrent")),
                            db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Drop a .torrent file."""
    data = await file.read(5_000_001)
    if len(data) > 5_000_000 or not data.startswith(b"d"):
        raise ApiError(422, "invalid_input", "That is not a .torrent file.")
    try:
        torrents.info_hash(data)
        h = await torrents.engine(request.app.state.http, torrents.qbit_settings(db, settings)).add("file", data)
    except (torrents.TorrentError, ValueError) as e:
        raise _fail(e if isinstance(e, torrents.TorrentError) else torrents.TorrentError("That is not a .torrent file.")) from e
    name = (file.filename or "torrent").removesuffix(".torrent")
    return SendOut(job_id=_start(db, request, user, h, name, size=len(data)))
