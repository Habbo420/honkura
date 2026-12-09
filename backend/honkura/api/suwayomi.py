"""Suwayomi: extension repositories, extensions and which of their sources appear in Browse (B5).

Everything here is admin-only, except extension icons. Honkura ships with no repositories:
the admin chooses what to add and is responsible for it (see the README's legal note)."""

from collections.abc import Awaitable, Callable
from typing import TypeVar

import anyio.from_thread
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from ..deps import current_user, get_db, require_admin
from ..errors import ApiError, not_found
from ..files.comics import MEDIA_TYPES, sniff_image
from ..models import Source as SourceRow
from ..models import User
from ..sources.base import SourceError
from ..sources.suwayomi import SuwayomiClient, SuwayomiSource, connection, is_suwayomi_path

router = APIRouter(prefix="/suwayomi", tags=["suwayomi (mihon-style extensions)"])
T = TypeVar("T")


class Status(BaseModel):
    configured: bool
    reachable: bool
    version: str | None = None
    error: str | None = None


class Store(BaseModel):
    name: str
    index_url: str


class StoreIn(BaseModel):
    index_url: str = Field(min_length=8, max_length=1000)


class Extension(BaseModel):
    pkg_name: str
    name: str
    lang: str
    version: str
    installed: bool
    has_update: bool
    obsolete: bool
    nsfw: bool
    icon_url: str | None
    store: str | None


class RemoteSource(BaseModel):
    remote_source: str
    name: str
    display_name: str
    lang: str
    nsfw: bool
    extension: str
    icon_url: str | None
    source_id: int | None  # set when it is already in Browse


class AddSourceIn(BaseModel):
    remote_source: str = Field(min_length=1, max_length=40)


def _run(request: Request, fn: Callable[[SuwayomiClient], Awaitable[T]]) -> T:
    async def go():
        return await fn(SuwayomiClient(request.app.state.http))
    try:
        return anyio.from_thread.run(go)
    except SourceError as e:
        raise ApiError(502, "suwayomi_error", str(e)) from e


def _icon(path: str | None) -> str | None:
    if not path or not is_suwayomi_path(path):
        return None
    from urllib.parse import quote
    return f"/api/v1/suwayomi/icon?path={quote(path, safe='')}"


EXT_FIELDS = "pkgName name lang versionName isInstalled hasUpdate isObsolete contentWarning iconUrl extensionStore{name}"


def _ext(e: dict) -> Extension:
    return Extension(pkg_name=e["pkgName"], name=e["name"], lang=e["lang"], version=e["versionName"],
                     installed=e["isInstalled"], has_update=e["hasUpdate"], obsolete=e["isObsolete"],
                     nsfw=e.get("contentWarning") == "NSFW", icon_url=_icon(e.get("iconUrl")),
                     store=(e.get("extensionStore") or {}).get("name"))


@router.get("/status", response_model=Status)
def status(request: Request, _admin: User = Depends(require_admin)):
    """Is Suwayomi set up and answering?"""
    if not connection().url:
        return Status(configured=False, reachable=False, error="No Suwayomi address yet.")
    try:
        data = _run(request, lambda c: c.gql("{aboutServer{name version}}"))
    except ApiError as e:
        return Status(configured=True, reachable=False, error=e.message)
    return Status(configured=True, reachable=True, version=data["aboutServer"]["version"])


# ---------- repositories ----------


@router.get("/stores", response_model=list[Store])
def list_stores(request: Request, _admin: User = Depends(require_admin)):
    data = _run(request, lambda c: c.gql("{extensionStores{nodes{name indexUrl}}}"))
    return [Store(name=s["name"], index_url=s["indexUrl"]) for s in data["extensionStores"]["nodes"]]


@router.post("/stores", response_model=list[Store], status_code=201)
def add_store(body: StoreIn, request: Request, admin: User = Depends(require_admin)):
    """Add an extension repository (its index address, as Mihon uses)."""
    url = body.index_url.strip()
    if not url.startswith("https://"):
        raise ApiError(422, "invalid_input", "A repository address starts with https://.")
    _run(request, lambda c: c.gql("mutation($u:String!){addExtensionStore(input:{indexUrl:$u}){clientMutationId}}",
                                   {"u": url}))
    return list_stores(request, admin)


@router.delete("/stores", status_code=204)
def remove_store(request: Request, index_url: str = Query(..., max_length=1000),
                 _admin: User = Depends(require_admin)):
    _run(request, lambda c: c.gql(
        "mutation($u:String!){removeExtensionStore(input:{indexUrl:$u}){clientMutationId}}", {"u": index_url}))


# ---------- extensions ----------


@router.get("/extensions", response_model=list[Extension])
def list_extensions(request: Request, refresh: bool = False, _admin: User = Depends(require_admin)):
    """Extensions from the repositories. refresh=true downloads the repositories' lists again."""
    if refresh:
        data = _run(request, lambda c: c.gql("mutation{fetchExtensions(input:{}){extensions{%s}}}" % EXT_FIELDS))
        items = data["fetchExtensions"]["extensions"]
    else:
        data = _run(request, lambda c: c.gql("{extensions{nodes{%s}}}" % EXT_FIELDS))
        items = data["extensions"]["nodes"]
    exts = [_ext(e) for e in items]
    exts.sort(key=lambda e: (not e.installed, not e.has_update, e.name.lower()))
    return exts


def _change_extension(request: Request, pkg: str, action: str) -> Extension:
    data = _run(request, lambda c: c.gql(
        "mutation($id:String!,$p:UpdateExtensionPatchInput!){updateExtension(input:{id:$id,patch:$p})"
        "{extension{%s}}}" % EXT_FIELDS, {"id": pkg, "p": {action: True}}))
    ext = data["updateExtension"]["extension"]
    if ext is None:
        raise not_found("extension")
    return _ext(ext)


@router.post("/extensions/{pkg}/install", response_model=Extension)
def install_extension(pkg: str, request: Request, _admin: User = Depends(require_admin)):
    return _change_extension(request, pkg, "install")


@router.post("/extensions/{pkg}/update", response_model=Extension)
def update_extension(pkg: str, request: Request, _admin: User = Depends(require_admin)):
    return _change_extension(request, pkg, "update")


@router.post("/extensions/{pkg}/uninstall", response_model=Extension)
def uninstall_extension(pkg: str, request: Request, db: DbSession = Depends(get_db),
                        _admin: User = Depends(require_admin)):
    """Remove an extension. Its sources stay listed in Honkura but stop working until it is back,
    so turn them off or remove them too."""
    return _change_extension(request, pkg, "uninstall")


# ---------- sources ----------


@router.get("/sources", response_model=list[RemoteSource])
def list_remote_sources(request: Request, db: DbSession = Depends(get_db), _admin: User = Depends(require_admin)):
    """Sources of the installed extensions, and which ones are already in Browse."""
    data = _run(request, lambda c: c.gql(
        "{sources{nodes{id name displayName lang contentWarning iconUrl extension{name pkgName}}}}"))
    added = {str((row.settings or {}).get("remote_source")): row.id for row in db.scalars(
        select(SourceRow).where(SourceRow.adapter == SuwayomiSource.adapter)).all()}
    out = [RemoteSource(remote_source=str(s["id"]), name=s["name"], display_name=s["displayName"], lang=s["lang"],
                        nsfw=s.get("contentWarning") == "NSFW", extension=(s.get("extension") or {}).get("name", ""),
                        icon_url=_icon(s.get("iconUrl")), source_id=added.get(str(s["id"])))
           for s in data["sources"]["nodes"]]
    out.sort(key=lambda s: (s.source_id is None, s.extension.lower(), s.lang != "en", s.lang))
    return out


@router.post("/sources", status_code=201)
def add_remote_source(body: AddSourceIn, request: Request, db: DbSession = Depends(get_db),
                      _admin: User = Depends(require_admin)):
    """Show one of Suwayomi's sources in Browse."""
    existing = next((row for row in db.scalars(select(SourceRow).where(SourceRow.adapter == SuwayomiSource.adapter))
                     if str((row.settings or {}).get("remote_source")) == body.remote_source), None)
    if existing is not None:
        existing.enabled = True
        db.commit()
        return {"source_id": existing.id}
    data = _run(request, lambda c: c.gql("query($id:LongString!){source(id:$id){id displayName lang}}",
                                         {"id": body.remote_source}))
    src = data["source"]
    position = (db.scalar(select(func.max(SourceRow.position))) or 0) + 1
    row = SourceRow(adapter=SuwayomiSource.adapter, name=src["displayName"], enabled=True, position=position,
                    settings={"remote_source": str(src["id"]), "lang": src["lang"]})
    db.add(row)
    db.commit()
    return {"source_id": row.id}


@router.delete("/sources/{source_id}", status_code=204)
def remove_remote_source(source_id: int, db: DbSession = Depends(get_db), _admin: User = Depends(require_admin)):
    """Take a Suwayomi source out of Browse. Downloaded chapters stay on the server; series lose
    this source as a place to download from."""
    row = db.get(SourceRow, source_id)
    if row is None or row.adapter != SuwayomiSource.adapter:
        raise not_found("source")
    db.delete(row)
    db.commit()


@router.get("/icon")
def icon(request: Request, path: str = Query(..., max_length=500), _user: User = Depends(current_user)):
    """Extension icons, fetched by the server so browsers only talk to Honkura."""
    if not path.startswith("/api/v1/extension/icon/") or ".." in path:
        raise ApiError(400, "bad_image_url", "Not an extension icon.")
    data = _run(request, lambda c: c.get_bytes(path))
    ext = sniff_image(data)
    if ext is None:
        raise not_found("icon")
    return Response(data, media_type=MEDIA_TYPES[ext], headers={"Cache-Control": "private, max-age=86400"})
