"""Books through torrents: search Prowlarr, hand the torrent to qBittorrent, watch it in the
download queue, and import the book when it is done (T1-T4).

Honkura ships with no indexers; the admin adds them in Prowlarr. Prowlarr's links carry its
API key, so search results stay on the server and browsers get a short-lived token instead.

When qBittorrent finishes, the book files are linked or copied out of its folder (so it can
keep seeding), matched with the file's own details or Open Library, and imported. Anything
that is not a confident match goes to the Import inbox.
"""

import asyncio
import base64
import hashlib
import logging
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

import httpx
from sqlalchemy.orm import Session as DbSession

from . import appsettings, metadata
from .config import Settings
from .files.epub import BookInfo, EpubError, read_epub
from .importer import import_file
from .jobs import JobContext, JobFailed, JobStopped
from .models import ImportInbox, Job, User
from .sources.base import _describe, new_client

log = logging.getLogger("honkura.torrents")

BOOK_EXTS = {".epub", ".pdf"}
COMIC_EXTS = {".cbz", ".cbr"}
IMPORT_EXTS = BOOK_EXTS | COMIC_EXTS
FORMAT_ORDER = {".epub": 0, ".pdf": 1, ".cbz": 2, ".cbr": 3}
CATEGORIES = {"ebooks": [7020], "books": [7000], "comics": [7030], "all": []}
POLL_SECONDS = 3.0
DONE_STATES = {"uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP"}
STATE_TEXT = {
    "metaDL": "Getting the torrent's details", "stalledDL": "Waiting for peers", "queuedDL": "Waiting in the torrent client's queue",
    "checkingDL": "Checking files", "checkingResumeData": "Checking files", "allocating": "Making room on disk",
    "moving": "Moving files", "forcedMetaDL": "Getting the torrent's details",
}


class TorrentError(Exception):
    """Prowlarr or qBittorrent failed. The message is shown to the user."""


def _err(service: str, e: Exception) -> TorrentError:
    return TorrentError(f"Could not reach {service} ({_describe(e)}).")


# ---------- settings ----------


def prowlarr_settings(db: DbSession, settings: Settings) -> dict:
    return appsettings.get(db, settings, "prowlarr")


def qbit_settings(db: DbSession, settings: Settings) -> dict:
    return appsettings.get(db, settings, "qbittorrent")


# ---------- Prowlarr ----------


@dataclass
class Release:
    title: str
    size: int
    seeders: int | None
    leechers: int | None
    indexer: str
    published: str | None
    download_url: str | None
    magnet_url: str | None
    info_hash: str | None
    categories: list[str] = field(default_factory=list)


class Prowlarr:
    def __init__(self, http: httpx.AsyncClient, conf: dict):
        self.http = http
        self.url = (conf.get("url") or "").rstrip("/")
        self.key = conf.get("api_key") or ""

    def _check(self):
        if not self.url or not self.key:
            raise TorrentError("Prowlarr is not set up. An admin can add its address and API key in Settings.")

    async def _get(self, path: str, params=None, timeout: float = 60) -> httpx.Response:
        self._check()
        try:
            r = await self.http.get(f"{self.url}{path}", params=params, headers={"X-Api-Key": self.key},
                                    timeout=timeout)
        except httpx.HTTPError as e:
            raise _err("Prowlarr", e) from e
        if r.status_code == 401:
            raise TorrentError("Prowlarr refused the API key. Check it in Settings.")
        if r.status_code >= 400:
            raise TorrentError(f"Prowlarr answered with an error (HTTP {r.status_code}).")
        return r

    async def version(self) -> str:
        return (await self._get("/api/v1/system/status", timeout=15)).json().get("version", "?")

    async def search(self, query: str, categories: list[int]) -> list[Release]:
        params: list[tuple[str, str]] = [("query", query), ("type", "search"), ("limit", "100")]
        params += [("categories", str(c)) for c in categories]
        data = (await self._get("/api/v1/search", params=params, timeout=90)).json()
        out = []
        for r in data if isinstance(data, list) else []:
            if r.get("protocol") != "torrent":
                continue  # usenet is not supported
            out.append(Release(
                title=r.get("title") or "?", size=int(r.get("size") or 0), seeders=r.get("seeders"),
                leechers=r.get("leechers"), indexer=r.get("indexer") or "?", published=r.get("publishDate"),
                download_url=r.get("downloadUrl"), magnet_url=r.get("magnetUrl"), info_hash=r.get("infoHash") or None,
                categories=[c.get("name") for c in r.get("categories") or [] if c.get("name")]))
        out.sort(key=lambda r: (r.seeders or 0), reverse=True)
        return out

    async def fetch(self, release: Release) -> tuple[str, bytes | str]:
        """The torrent itself: ("magnet", link) or ("file", .torrent bytes)."""
        if release.magnet_url and release.magnet_url.startswith("magnet:"):
            return "magnet", release.magnet_url
        if not release.download_url:
            raise TorrentError("This result has no download link.")
        url = release.download_url
        for _ in range(5):  # follow redirects by hand: the last one may be a magnet link
            try:
                r = await self.http.get(url, timeout=60, follow_redirects=False)
            except httpx.HTTPError as e:
                raise _err("the indexer", e) from e
            if r.is_redirect:
                url = r.headers.get("location", "")
                if url.startswith("magnet:"):
                    return "magnet", url
                continue
            if r.status_code >= 400:
                raise TorrentError(f"The indexer would not give the torrent (HTTP {r.status_code}).")
            if r.content.startswith(b"d"):
                return "file", r.content
            raise TorrentError("The indexer sent something that is not a torrent.")
        raise TorrentError("The indexer sent too many redirects.")


# ---------- torrent ids ----------


def info_hash(torrent: bytes) -> str:
    """SHA-1 of the bencoded 'info' dictionary (the torrent's id)."""
    def skip(i: int) -> int:
        c = torrent[i:i + 1]
        if c == b"i":
            return torrent.index(b"e", i) + 1
        if c in (b"l", b"d"):
            i += 1
            while torrent[i:i + 1] != b"e":
                i = skip(i)
            return i + 1
        colon = torrent.index(b":", i)
        return colon + 1 + int(torrent[i:colon])

    if not torrent.startswith(b"d"):
        raise TorrentError("Not a torrent file.")
    i = 1
    while torrent[i:i + 1] != b"e":
        key_end = skip(i)
        colon = torrent.index(b":", i)
        key = torrent[colon + 1:key_end]
        value_end = skip(key_end)
        if key == b"info":
            return hashlib.sha1(torrent[key_end:value_end]).hexdigest()
        i = value_end
    raise TorrentError("The torrent file has no info section.")


def magnet_hash(magnet: str) -> str:
    m = re.search(r"xt=urn:btih:([0-9a-zA-Z]+)", magnet)
    if not m:
        raise TorrentError("The magnet link has no torrent id.")
    h = m.group(1)
    if len(h) == 32:  # base32
        h = base64.b32decode(h.upper()).hex()
    return h.lower()


# ---------- qBittorrent ----------

_sid: dict[str, str] = {}
_sid_lock = threading.Lock()


class QBittorrent:
    def __init__(self, http: httpx.AsyncClient, conf: dict):
        self.http = http
        self.conf = conf
        self.url = (conf.get("url") or "").rstrip("/")

    async def _login(self) -> None:
        try:
            r = await self.http.post(f"{self.url}/api/v2/auth/login", timeout=20, headers={"Referer": self.url},
                                     data={"username": self.conf.get("username") or "",
                                           "password": self.conf.get("password") or ""})
        except httpx.HTTPError as e:
            raise _err("qBittorrent", e) from e
        sid = r.cookies.get("SID")
        if r.status_code >= 400 or r.text.strip() == "Fails." or (not sid and r.status_code != 204):
            raise TorrentError("qBittorrent refused the login. Check the user name and password in Settings.")
        with _sid_lock:
            _sid[self.url] = sid or ""

    async def _call(self, method: str, path: str, **kw) -> httpx.Response:
        if not self.url:
            raise TorrentError("qBittorrent is not set up. An admin can add its address in Settings.")
        if self.url not in _sid:
            await self._login()
        for attempt in (1, 2):
            headers = {"Referer": self.url}
            if _sid.get(self.url):
                headers["Cookie"] = f"SID={_sid[self.url]}"
            try:
                r = await self.http.request(method, f"{self.url}/api/v2{path}", timeout=30, headers=headers, **kw)
            except httpx.HTTPError as e:
                raise _err("qBittorrent", e) from e
            if r.status_code == 403 and attempt == 1:
                await self._login()
                continue
            if r.status_code == 404 and path in ("/torrents/stop", "/torrents/start"):
                return r  # older qBittorrent: the caller tries pause/resume
            if r.status_code >= 400:
                raise TorrentError(f"qBittorrent answered with an error (HTTP {r.status_code}): {r.text[:200]}")
            return r
        raise TorrentError("qBittorrent refused the login.")

    async def version(self) -> str:
        return (await self._call("GET", "/app/version")).text.strip()

    async def add(self, kind: str, torrent: bytes | str) -> str:
        data = {"category": self.conf.get("category") or "honkura", "tags": "honkura"}
        if self.conf.get("save_path"):
            data["savepath"] = self.conf["save_path"]
        if kind == "magnet":
            data["urls"] = torrent
            r = await self._call("POST", "/torrents/add", data=data)
            expected = magnet_hash(torrent)  # type: ignore[arg-type]
        else:
            r = await self._call("POST", "/torrents/add", data=data,
                                 files={"torrents": ("book.torrent", torrent, "application/x-bittorrent")})
            expected = info_hash(torrent)  # type: ignore[arg-type]
        if r.text.strip() == "Fails.":
            raise TorrentError("qBittorrent did not accept the torrent (maybe it is already there).")
        return expected

    async def info(self, h: str) -> dict | None:
        items = (await self._call("GET", "/torrents/info", params={"hashes": h})).json()
        return items[0] if items else None

    async def files(self, h: str) -> list[dict]:
        return (await self._call("GET", "/torrents/files", params={"hash": h})).json()

    async def skip_files(self, h: str, indexes: list[int]) -> None:
        if indexes:
            await self._call("POST", "/torrents/filePrio",
                             data={"hash": h, "id": "|".join(map(str, indexes)), "priority": "0"})

    async def pause(self, h: str) -> None:
        r = await self._call("POST", "/torrents/stop", data={"hashes": h})
        if r.status_code == 404:
            await self._call("POST", "/torrents/pause", data={"hashes": h})

    async def resume(self, h: str) -> None:
        r = await self._call("POST", "/torrents/start", data={"hashes": h})
        if r.status_code == 404:
            await self._call("POST", "/torrents/resume", data={"hashes": h})

    async def delete(self, h: str, delete_files: bool) -> None:
        await self._call("POST", "/torrents/delete", data={"hashes": h, "deleteFiles": str(delete_files).lower()})


class Transmission:
    """Transmission (open source, no account needed by default). Speaks the same small set of calls as
    QBittorrent below and answers in the same shapes, so the rest of Honkura does not care which one is used."""

    def __init__(self, http: httpx.AsyncClient, conf: dict):
        self.http = http
        self.conf = conf
        url = (conf.get("url") or "").rstrip("/")
        self.url = url if url.endswith("/rpc") else f"{url}/transmission/rpc" if url else ""

    async def _rpc(self, method: str, **arguments) -> dict:
        if not self.url:
            raise TorrentError("The torrent client is not set up. An admin can add its address in Settings.")
        auth = (self.conf["username"], self.conf.get("password") or "") if self.conf.get("username") else None
        for attempt in (1, 2):
            headers = {"X-Transmission-Session-Id": _tsid.get(self.url, "")}
            try:
                r = await self.http.post(self.url, json={"method": method, "arguments": arguments}, headers=headers,
                                         auth=auth, timeout=30)
            except httpx.HTTPError as e:
                raise _err("Transmission", e) from e
            if r.status_code == 409 and attempt == 1:  # Transmission hands out a session id on the first call
                _tsid[self.url] = r.headers.get("X-Transmission-Session-Id", "")
                continue
            if r.status_code == 401:
                raise TorrentError("Transmission asked for a login. Enter its user name and password in Settings.")
            if r.status_code >= 400:
                raise TorrentError(f"Transmission answered with an error (HTTP {r.status_code}).")
            try:
                data = r.json()
            except ValueError as e:
                raise TorrentError("That address did not answer like Transmission. Check it in Settings.") from e
            if data.get("result") != "success":
                raise TorrentError(f"Transmission: {data.get('result')}")
            return data.get("arguments") or {}
        raise TorrentError("Transmission would not accept the request.")

    async def version(self) -> str:
        return str((await self._rpc("session-get")).get("version", "")).split(" ")[0]

    async def add(self, kind: str, torrent: bytes | str) -> str:
        args: dict = {"labels": ["honkura"]}
        if self.conf.get("save_path"):
            args["download-dir"] = self.conf["save_path"]
        if kind == "magnet":
            args["filename"] = torrent
        else:
            args["metainfo"] = base64.b64encode(torrent).decode()  # type: ignore[arg-type]
        out = await self._rpc("torrent-add", **args)
        got = out.get("torrent-added") or out.get("torrent-duplicate") or {}
        h = (got.get("hashString") or "").lower()
        if not h:
            raise TorrentError("Transmission did not accept the torrent.")
        return h

    async def _get(self, h: str, *fields: str) -> dict | None:
        items = (await self._rpc("torrent-get", ids=[h], fields=list(fields))).get("torrents") or []
        return items[0] if items else None

    async def info(self, h: str) -> dict | None:
        t = await self._get(h, "status", "percentDone", "rateDownload", "eta", "downloadDir", "error",
                            "metadataPercentComplete", "leftUntilDone", "sizeWhenDone")
        if t is None:
            return None
        status, total = t["status"], t.get("sizeWhenDone") or 0
        progress = 1.0 if status in (5, 6) else (1 - t.get("leftUntilDone", 0) / total if total else 0.0)
        done = progress >= 1
        if t.get("error"):
            state = "error"
        elif status == 0:
            state = "pausedUP" if done else "pausedDL"
        elif status in (1, 2):
            state = "checkingUP" if done else "checkingDL"
        elif status == 3:
            state = "queuedDL"
        elif status == 4:
            state = "downloading" if t.get("metadataPercentComplete", 1) >= 1 else "metaDL"
        else:
            state = "uploading"
        return {"state": state, "progress": progress, "dlspeed": t.get("rateDownload", 0), "eta": t.get("eta", 0),
                "save_path": t.get("downloadDir", "")}

    async def files(self, h: str) -> list[dict]:
        t = await self._get(h, "files", "fileStats") or {}
        stats = t.get("fileStats") or []
        return [{"name": f["name"], "index": i, "priority": 1 if (stats[i]["wanted"] if i < len(stats) else True) else 0}
                for i, f in enumerate(t.get("files") or [])]

    async def skip_files(self, h: str, indexes: list[int]) -> None:
        if indexes:
            await self._rpc("torrent-set", ids=[h], **{"files-unwanted": indexes})

    async def pause(self, h: str) -> None:
        await self._rpc("torrent-stop", ids=[h])

    async def resume(self, h: str) -> None:
        await self._rpc("torrent-start", ids=[h])

    async def delete(self, h: str, delete_files: bool) -> None:
        await self._rpc("torrent-remove", ids=[h], **{"delete-local-data": delete_files})


_tsid: dict[str, str] = {}


def engine(http: httpx.AsyncClient, conf: dict):
    """The download program Honkura hands torrents to: Transmission (default) or qBittorrent."""
    return QBittorrent(http, conf) if conf.get("engine") == "qbittorrent" else Transmission(http, conf)


def local_path(conf: dict, remote: str) -> Path:
    """Turn a path as qBittorrent sees it into one Honkura can open (Settings: folder mapping)."""
    remote_prefix = (conf.get("path_from") or "").rstrip("/")
    local_prefix = (conf.get("path_to") or "").rstrip("/")
    if remote_prefix and (remote == remote_prefix or remote.startswith(remote_prefix + "/")):
        return Path(local_prefix + remote[len(remote_prefix):])
    return Path(remote)


# ---------- search tokens (keep Prowlarr's links on the server) ----------

_releases: dict[str, tuple[float, Release]] = {}
_releases_lock = threading.Lock()
TOKEN_TTL = 6 * 3600


def remember(release: Release) -> str:
    token = secrets.token_urlsafe(16)
    now = time.time()
    with _releases_lock:
        for k in [k for k, (t, _) in _releases.items() if now - t > TOKEN_TTL]:
            del _releases[k]
        _releases[token] = (now, release)
    return token


def recall(token: str) -> Release | None:
    with _releases_lock:
        item = _releases.get(token)
    return item[1] if item and time.time() - item[0] <= TOKEN_TTL else None


# ---------- sending a release to qBittorrent ----------


async def send(http: httpx.AsyncClient, pconf: dict, qconf: dict, release: Release) -> str:
    """Fetch the torrent through Prowlarr and add it to qBittorrent. Returns the torrent's hash."""
    kind, torrent = await Prowlarr(http, pconf).fetch(release)
    return await engine(http, qconf).add(kind, torrent)


# ---------- the torrent job ----------


def torrent_handler(db: DbSession, settings: Settings, job: Job, ctx: JobContext) -> str:
    qconf = qbit_settings(db, settings)
    h = job.params.get("hash")
    if not h:
        raise JobFailed("This job has no torrent.")
    try:
        files = asyncio.run(_watch(qconf, h, job, ctx))
    except JobStopped as stop:
        _follow_user(qconf, h, ctx, stop)
        raise
    except TorrentError as e:
        raise JobFailed(str(e)) from e

    ctx.progress(96, "Importing")
    user = db.get(User, job.user_id) if job.user_id else None
    if user is None:
        raise JobFailed("The account that asked for this was deleted.")
    message = import_torrent_files(db, settings, user, job, files, job.params.get("label") or "")
    if qconf.get("remove_after_import"):
        try:
            asyncio.run(_with_qbit(qconf, lambda q: q.delete(h, delete_files=True)))
        except TorrentError as e:
            log.warning("could not remove torrent %s: %s", h, e)
    return message


async def _with_qbit(qconf: dict, fn):
    async with new_client() as http:
        return await fn(engine(http, qconf))


def _follow_user(qconf: dict, h: str, ctx: JobContext, stop: JobStopped) -> None:
    """Paused or cancelled in Honkura: do the same in the torrent client."""
    reason = str(stop)
    try:
        if reason == "paused":
            asyncio.run(_with_qbit(qconf, lambda q: q.pause(h)))
        elif reason in ("cancelled", "deleted"):
            asyncio.run(_with_qbit(qconf, lambda q: q.delete(h, delete_files=True)))
    except TorrentError as e:
        log.warning("could not %s torrent %s in the torrent client: %s", reason, h, e)


async def _watch(qconf: dict, h: str, job: Job, ctx: JobContext) -> list[Path]:
    """Poll qBittorrent until the torrent is complete. Returns the local paths of its book files."""
    async with new_client() as http:
        q = engine(http, qconf)
        info = await q.info(h)
        if info is None:
            raise TorrentError("The torrent is no longer in the torrent client. It may have been removed there.")
        if info.get("state") in ("pausedDL", "stoppedDL"):
            await q.resume(h)  # resumed in Honkura
        skipped = False
        while True:
            await asyncio.to_thread(ctx.check)
            info = await q.info(h)
            if info is None:
                raise TorrentError("The torrent was removed from the torrent client.")
            state = info.get("state", "")
            if not skipped and state not in ("metaDL", "forcedMetaDL"):
                skipped = True
                if qconf.get("only_book_files", True):
                    files = await q.files(h)
                    if not any(Path(f["name"]).suffix.lower() in IMPORT_EXTS for f in files):
                        try:
                            await q.pause(h)  # nothing Honkura can import: do not waste the download
                        except TorrentError:
                            pass
                        raise TorrentError("This torrent has no EPUB, PDF, CBZ or CBR files, so Honkura can't import it. "
                                           "It is paused in the torrent client; remove it there if you don't want it.")
                    else:
                        await q.skip_files(h, [f.get("index", i) for i, f in enumerate(files)
                                               if Path(f["name"]).suffix.lower() not in IMPORT_EXTS])
                        continue  # progress changes once files are skipped
            progress = float(info.get("progress") or 0)
            if state == "error":
                raise TorrentError("The torrent client reports an error with this torrent. Look at it in the torrent client.")
            if state == "missingFiles":
                raise TorrentError("The torrent client can't find this torrent's files any more.")
            if progress >= 1 and state in DONE_STATES:
                break
            speed = int(info.get("dlspeed") or 0)
            eta = int(info.get("eta") or 0)
            text = STATE_TEXT.get(state) or (
                f"Downloading · {_rate(speed)}" + (f" · {_duration(eta)} left" if 0 < eta < 8640000 else ""))
            await asyncio.to_thread(ctx.progress, min(95, progress * 95), text)
            await asyncio.to_thread(ctx.sleep, POLL_SECONDS)

        files = await q.files(h)
        save = info.get("save_path") or ""
        out = []
        for f in files:
            if f.get("priority", 1) == 0 or Path(f["name"]).suffix.lower() not in IMPORT_EXTS:
                continue
            out.append(local_path(qconf, str(PurePosixPath(save) / f["name"])))
        if not out:
            raise TorrentError("The torrent has no EPUB, PDF, CBZ or CBR files to import.")
        missing = [p for p in out if not p.is_file()]
        if missing:
            raise TorrentError(f"Honkura can't see the downloaded file {missing[0]}. Check the folder mapping "
                               "in Settings → Torrents.")
        return out


def _rate(bps: int) -> str:
    return f"{bps / 1_048_576:.1f} MB/s" if bps >= 1_048_576 else f"{bps // 1024} KB/s"


def _duration(s: int) -> str:
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{round(s / 60)} min"
    return f"{s / 3600:.1f} h"


# ---------- importing what came down ----------


def _stage_copy(settings: Settings, src: Path) -> Path:
    """A copy (or hard link) the importer may delete; the torrent's own file stays for seeding."""
    dst = settings.data_dir / "tmp" / f"torrent-{uuid.uuid4().hex}{src.suffix.lower()}"
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
    return dst


def _groups(files: list[Path]) -> list[list[Path]]:
    """The same book in several formats (book.epub, book.pdf) is one group, best format first."""
    groups: dict[tuple[str, str], list[Path]] = {}
    for f in files:
        if f.suffix.lower() in BOOK_EXTS:
            groups.setdefault((str(f.parent), f.stem.lower()), []).append(f)
        else:
            groups[(str(f), "")] = [f]
    return [sorted(g, key=lambda p: FORMAT_ORDER.get(p.suffix.lower(), 9)) for g in groups.values()]


def import_torrent_files(db: DbSession, settings: Settings, user: User, job: Job | None, files: list[Path],
                         release_title: str) -> str:
    added: list[str] = []
    inbox = 0
    failed: list[str] = []
    groups = _groups(files)
    for group in groups:
        primary = group[0]
        ext = primary.suffix.lower()
        if ext in COMIC_EXTS:
            res = import_file(db, settings, _stage_copy(settings, primary), primary.name, user)
            if res.status == "failed":
                failed.append(f"{primary.name}: {res.message}")
            else:
                added.append(res.message)
            continue
        # Books: decide what this is.
        file_title, file_authors = None, []
        if ext == ".epub":
            try:
                info = read_epub(primary)
                file_title, file_authors = info.title, info.authors
            except EpubError:
                pass
        hint = release_title if len(groups) == 1 and release_title else primary.name
        decision = asyncio.run(_decide(file_title, file_authors, hint))
        if not decision.confident:
            for f in group:
                _to_inbox(db, settings, user, job, f, decision)
                inbox += 1
            continue
        meta = BookInfo(title=decision.title, authors=decision.authors)
        if decision.best is not None:
            meta = asyncio.run(_details(decision.best))
        formats = []
        for f in group:
            res = import_file(db, settings, _stage_copy(settings, f), f.name, user, meta=meta)
            if res.status == "failed":
                failed.append(f"{f.name}: {res.message}")
            else:
                formats.append(f.suffix.lstrip(".").upper())
        if formats:
            by = f" by {', '.join(meta.authors)}" if meta.authors else ""
            added.append(f"{meta.title}{by} ({', '.join(formats)})")
    db.commit()

    parts = []
    if added:
        parts.append("Added " + "; ".join(added) + ".")
    if inbox:
        parts.append(f"{inbox} file{'s' if inbox > 1 else ''} need{'' if inbox > 1 else 's'} a look in the Import inbox.")
    if failed:
        parts.append("Could not import: " + "; ".join(failed[:3]))
    if not added and not inbox:
        raise JobFailed(" ".join(parts) or "Nothing could be imported.")
    return " ".join(parts)


async def _decide(title, authors, hint):
    async with new_client() as http:
        return await metadata.decide(http, title, authors, hint)


async def _details(candidate):
    async with new_client() as http:
        return await metadata.details(http, candidate)


def _to_inbox(db: DbSession, settings: Settings, user: User, job: Job | None, src: Path,
              decision: metadata.Decision) -> ImportInbox:
    folder = settings.data_dir / "inbox" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    dst = folder / src.name
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
    item = ImportInbox(user_id=user.id, job_id=job.id if job else None,
                       path=dst.relative_to(settings.data_dir).as_posix(), original_name=src.name,
                       format=src.suffix.lstrip(".").lower(), size=dst.stat().st_size,
                       guessed_title=decision.title, guessed_authors=decision.authors, reason=decision.reason,
                       candidates=[c.dict() for c in decision.candidates])
    db.add(item)
    db.flush()
    return item


@dataclass
class Status:
    configured: bool
    reachable: bool
    version: str | None = None
    error: str | None = None

    def dict(self):
        return asdict(self)


async def status(http: httpx.AsyncClient, pconf: dict, qconf: dict) -> tuple[Status, Status]:
    async def one(configured: bool, call):
        if not configured:
            return Status(False, False, error="Not set up yet.")
        try:
            return Status(True, True, version=await call())
        except TorrentError as e:
            return Status(True, False, error=str(e))
    p = await one(bool(pconf.get("url") and pconf.get("api_key")), Prowlarr(http, pconf).version)
    q = await one(bool(qconf.get("url")), engine(http, qconf).version)
    return p, q

