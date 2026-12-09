"""Novel plugins (LNReader format): add a plugin list address, install plugins, run them in the Node host.

Honkura ships no plugins and no list. An admin pastes the address of a plugin list (a JSON file);
installing a plugin downloads its JavaScript file to the server. Plugins are other people's code:
they run in a separate Node.js process that can read only the plugin folder and can reach only the
public internet."""

import json
import re
import time

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import appsettings
from ..config import Settings
from ..deps import get_db, get_settings, require_admin
from ..errors import ApiError, not_found
from ..models import NovelPlugin, Source, User
from ..novelplugins.host import NovelPluginError, get_host
from ..sources.novel import NovelSource, public_url

router = APIRouter(prefix="/novel", tags=["novel plugins"])

MAX_PLUGIN_BYTES = 3_000_000
MAX_MANIFEST_BYTES = 8_000_000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,99}$")
_manifests: dict[str, tuple[float, list[dict]]] = {}
MANIFEST_TTL = 300


class Status(BaseModel):
    available: bool
    message: str


class RepoIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=1000)


class PluginOut(BaseModel):
    id: str
    name: str
    site: str | None
    lang: str | None
    version: str
    installed: bool
    installed_version: str | None
    update_available: bool
    repo_url: str | None
    source_id: int | None = None


def _repos(db: DbSession, settings: Settings) -> list[str]:
    return appsettings.get(db, settings, "novel_repos")


def _check_url(url: str) -> str:
    url = url.strip()
    if not url.startswith("https://") or " " in url or not public_url(url):
        raise ApiError(422, "invalid_input", "Enter an https:// address on the public internet.")
    return url


async def _fetch(request: Request, url: str, limit: int) -> bytes:
    try:
        async with request.app.state.http.stream("GET", url, timeout=30) as r:
            if r.status_code >= 400:
                raise ApiError(502, "fetch_failed", f"The address answered with HTTP {r.status_code}.")
            chunks, size = [], 0
            async for chunk in r.aiter_bytes():
                size += len(chunk)
                if size > limit:
                    raise ApiError(502, "too_big", "That file is too big.")
                chunks.append(chunk)
            return b"".join(chunks)
    except httpx.HTTPError as e:
        raise ApiError(502, "fetch_failed", "Could not download that address.") from e


async def _manifest(request: Request, repo: str, force: bool = False) -> list[dict]:
    hit = _manifests.get(repo)
    if hit and not force and time.time() - hit[0] < MANIFEST_TTL:
        return hit[1]
    raw = await _fetch(request, repo, MAX_MANIFEST_BYTES)
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise ApiError(502, "bad_manifest", "That address is not a plugin list (not valid JSON).") from e
    if not isinstance(data, list):
        raise ApiError(502, "bad_manifest", "That address is not a plugin list.")
    out = []
    for p in data:
        if isinstance(p, dict) and ID_RE.match(str(p.get("id", ""))) and p.get("url") and p.get("name"):
            out.append({"id": str(p["id"]), "name": str(p["name"]), "site": p.get("site"), "lang": p.get("lang"),
                        "version": str(p.get("version", "")), "url": str(p["url"]), "repo": repo})
    _manifests[repo] = (time.time(), out)
    return out


@router.get("/status", response_model=Status)
def status(_admin: User = Depends(require_admin)):
    try:
        return Status(**get_host().status())
    except NovelPluginError as e:
        return Status(available=False, message=str(e))


@router.get("/repos", response_model=list[str])
def list_repos(_admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
               settings: Settings = Depends(get_settings)):
    return _repos(db, settings)


@router.post("/repos", response_model=list[str], status_code=201)
async def add_repo(body: RepoIn, request: Request, _admin: User = Depends(require_admin),
                   db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    url = _check_url(body.url)
    repos = _repos(db, settings)
    if url in repos:
        raise ApiError(409, "duplicate", "That plugin list is already added.")
    found = await _manifest(request, url, force=True)  # proves it works before saving
    if not found:
        raise ApiError(422, "invalid_input", "That plugin list has no plugins in it.")
    appsettings.put(db, "novel_repos", [*repos, url])
    db.commit()
    return [*repos, url]


@router.delete("/repos", status_code=204)
def remove_repo(url: str, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    repos = _repos(db, settings)
    if url not in repos:
        raise not_found("plugin list")
    appsettings.put(db, "novel_repos", [r for r in repos if r != url])
    _manifests.pop(url, None)
    db.commit()


def _source_for(db: DbSession, plugin_id: str) -> Source | None:
    for row in db.scalars(select(Source).where(Source.adapter == NovelSource.adapter)).all():
        if (row.settings or {}).get("plugin") == plugin_id:
            return row
    return None


def _out(db: DbSession, entry: dict, installed: dict[str, NovelPlugin]) -> PluginOut:
    have = installed.get(entry["id"])
    src = _source_for(db, entry["id"]) if have else None
    return PluginOut(id=entry["id"], name=entry["name"], site=entry.get("site"), lang=entry.get("lang"),
                     version=entry["version"], installed=have is not None,
                     installed_version=have.version if have else None,
                     update_available=bool(have and have.version != entry["version"]),
                     repo_url=entry.get("repo"), source_id=src.id if src and src.enabled else None)


@router.get("/plugins", response_model=list[PluginOut])
async def list_plugins(request: Request, refresh: bool = False, _admin: User = Depends(require_admin),
                       db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    installed = {p.id: p for p in db.scalars(select(NovelPlugin)).all()}
    seen: dict[str, dict] = {}
    for repo in _repos(db, settings):
        try:
            for entry in await _manifest(request, repo, force=refresh):
                seen.setdefault(entry["id"], entry)
        except ApiError:
            continue  # one broken list should not hide the others
    for p in installed.values():  # installed plugins whose list is gone still show up
        seen.setdefault(p.id, {"id": p.id, "name": p.name, "site": p.site, "lang": p.lang, "version": p.version,
                               "repo": p.repo_url})
    return sorted((_out(db, e, installed) for e in seen.values()), key=lambda p: (not p.installed, p.name.lower()))


@router.post("/plugins/{plugin_id}/install", response_model=PluginOut)
async def install_plugin(plugin_id: str, request: Request, _admin: User = Depends(require_admin),
                         db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    entry = None
    for repo in _repos(db, settings):
        try:
            entry = next((e for e in await _manifest(request, repo) if e["id"] == plugin_id), None)
        except ApiError:
            continue
        if entry:
            break
    if entry is None:
        raise not_found("plugin")
    url = _check_url(entry["url"])
    code = await _fetch(request, url, MAX_PLUGIN_BYTES)
    host = get_host()
    try:
        file = host.plugin_file(plugin_id)
    except NovelPluginError as e:
        raise ApiError(422, "invalid_input", str(e)) from e
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".js.part")
    tmp.write_bytes(code)
    try:
        # Prove it loads (in the sandbox) before keeping it.
        tmp.replace(file)
        host.unload(plugin_id)
        meta = await host.load(plugin_id)
    except NovelPluginError as e:
        file.unlink(missing_ok=True)
        raise ApiError(422, "bad_plugin", f"That plugin would not load: {e}") from e
    finally:
        tmp.unlink(missing_ok=True)
    row = db.get(NovelPlugin, plugin_id)
    if row is None:
        row = NovelPlugin(id=plugin_id, name=entry["name"], version=entry["version"])
        db.add(row)
    row.name, row.site, row.lang = entry["name"], entry.get("site") or meta.get("site"), entry.get("lang")
    row.version, row.repo_url = entry["version"], entry.get("repo")
    src = _source_for(db, plugin_id)
    if src is None:
        position = (db.scalar(select(Source.position).order_by(Source.position.desc()).limit(1)) or 0) + 1
        db.add(Source(adapter=NovelSource.adapter, name=f"{entry['name']} (novels)", enabled=True,
                      position=position, settings={"plugin": plugin_id}))
    else:
        src.enabled = True
        src.name = f"{entry['name']} (novels)"
    db.commit()
    return _out(db, entry, {plugin_id: row})


@router.post("/plugins/{plugin_id}/uninstall", status_code=204)
def uninstall_plugin(plugin_id: str, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db)):
    row = db.get(NovelPlugin, plugin_id)
    if row is None:
        raise not_found("plugin")
    host = get_host()
    host.unload(plugin_id)
    try:
        host.plugin_file(plugin_id).unlink(missing_ok=True)
    except NovelPluginError:
        pass
    src = _source_for(db, plugin_id)
    if src is not None:
        src.enabled = False  # kept (not deleted) so series already in the library keep their link
    db.delete(row)
    db.commit()
