"""Novel sources: LNReader-style plugins, run by the Node host in novelplugins/.

One installed plugin is one Honkura source with adapter "novel" and settings {"plugin": "<plugin id>"}.
A novel's chapters are text, not images: `chapter_text` returns the chapter's HTML."""

import ipaddress
import socket
from typing import ClassVar
from urllib.parse import urlparse

import httpx

from ..novelplugins.host import NovelPluginError, get_host
from .base import ChapterInfo, Page, SeriesDetail, SeriesSummary, Source, SourceError

STATUS = {"ongoing": "ongoing", "completed": "completed", "on hiatus": "hiatus", "cancelled": "cancelled",
          "publishing finished": "completed", "licensed": "licensed"}


def public_url(url: str) -> bool:
    """True for an http(s) address that points at the public internet (never this machine or a home network)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


def _error(e: NovelPluginError) -> SourceError:
    return SourceError(f"The plugin failed: {e}")


class NovelSource(Source):
    adapter: ClassVar[str] = "novel"
    display_name: ClassVar[str] = "Novel plugin"
    media: ClassVar[str] = "novel"
    default_settings: ClassVar[dict] = {"plugin": ""}

    @property
    def plugin(self) -> str:
        p = str(self.settings.get("plugin") or "")
        if not p:
            raise SourceError("This source is missing its plugin.")
        return p

    async def _call(self, op: str, **args):
        await self.limiter.wait()
        try:
            return await get_host().call(op, self.plugin, **args)
        except NovelPluginError as e:
            raise _error(e) from e

    @staticmethod
    def _summaries(items) -> list[SeriesSummary]:
        out = []
        for n in items or []:
            if n.get("path") and n.get("name"):
                out.append(SeriesSummary(remote_id=str(n["path"]), title=str(n["name"]).strip(),
                                         cover_url=n.get("cover") or None))
        return out

    async def popular(self, page: int) -> Page[SeriesSummary]:
        items = self._summaries(await self._call("popular", page=page, latest=False))
        return Page(items, bool(items))

    async def latest(self, page: int) -> Page[SeriesSummary]:
        items = self._summaries(await self._call("popular", page=page, latest=True))
        return Page(items, bool(items))

    async def search(self, query: str, page: int, filters: dict | None = None) -> Page[SeriesSummary]:
        items = self._summaries(await self._call("search", query=query, page=page))
        return Page(items, bool(items))

    async def _novel(self, series_id: str) -> dict:
        return await self._call("novel", path=series_id)

    async def series(self, series_id: str) -> SeriesDetail:
        n = await self._novel(series_id)
        genres = n.get("genres")
        tags = [g.strip() for g in genres.split(",")] if isinstance(genres, str) else list(genres or [])
        author = ", ".join(dict.fromkeys(a for a in (n.get("author"), n.get("artist")) if a)) or None
        status = STATUS.get(str(n.get("status") or "").lower())
        return SeriesDetail(remote_id=series_id, title=str(n.get("name") or series_id).strip(), author=author,
                            summary=n.get("summary") or None, status=status, tags=[t for t in tags if t],
                            cover_url=n.get("cover") or None)

    async def chapters(self, series_id: str) -> list[ChapterInfo]:
        n = await self._novel(series_id)
        out: list[ChapterInfo] = []
        seen: set[float] = set()
        for index, c in enumerate(n.get("chapters") or [], start=1):
            if not c.get("path"):
                continue
            number = c.get("chapterNumber")
            try:
                number = float(number)
            except (TypeError, ValueError):
                number = float(index)
            if number in seen or number <= 0:  # plugins sometimes repeat or skip numbers: keep reading order
                number = float(index)
                while number in seen:
                    number += 0.01
                number = round(number, 2)
            seen.add(number)
            out.append(ChapterInfo(remote_id=str(c["path"]), number=number, title=(c.get("name") or "").strip() or None))
        return out

    async def chapter_text(self, chapter_id: str) -> str:
        return await self._call("chapter", path=chapter_id)

    # Covers: the plugin's own image host, fetched by the server (never a private address).

    def allows_image(self, url: str) -> bool:
        return public_url(url)

    async def fetch_cover(self, url: str) -> bytes | None:
        if not public_url(url):
            return None
        try:
            r = await self.http.get(url, timeout=30, headers={"Referer": url})
            r.raise_for_status()
            return r.content
        except httpx.HTTPError:
            return None
