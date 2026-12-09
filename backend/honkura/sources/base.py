"""The adapter contract every manga source implements.

The rest of Honkura never knows whether a title came from MangaDex, a Mihon-style
extension or a custom scraper: it only calls these methods."""

import asyncio
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar, Generic, Literal, TypeVar
from urllib.parse import urlparse

import httpx

from .. import __version__

T = TypeVar("T")

# Sent with every request. Sources like MangaDex ask clients to identify themselves.
USER_AGENT = f"Honkura/{__version__} (self-hosted reader)"


class SourceError(Exception):
    """A source failed. The message is shown to the user."""


@dataclass
class Page(Generic[T]):
    items: list[T]
    has_next: bool


@dataclass
class SeriesSummary:
    remote_id: str
    title: str
    cover_url: str | None = None
    author: str | None = None
    status: str | None = None


@dataclass
class SeriesDetail:
    remote_id: str
    title: str
    alt_titles: list[str] = field(default_factory=list)
    author: str | None = None
    summary: str | None = None
    status: str | None = None
    tags: list[str] = field(default_factory=list)
    cover_url: str | None = None
    language: str | None = None
    url: str | None = None  # the series on the source's own website


@dataclass
class ChapterInfo:
    remote_id: str
    number: float
    title: str | None = None
    language: str = ""
    volume: str | None = None
    group: str | None = None
    page_count: int | None = None
    published_at: datetime | None = None


@dataclass
class PageRef:
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    fallback_url: str | None = None


@dataclass
class SourceHealth:
    state: Literal["ok", "degraded", "down"]
    message: str = ""


class RateLimiter:
    """At most `rate` calls per `per` seconds. Works across threads and event loops,
    so the web app and the download workers share one budget per source."""

    def __init__(self, rate: int, per: float):
        self.interval = per / rate
        self._next = 0.0
        self._lock = threading.Lock()

    async def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + self.interval
        delay = slot - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)


class Source:
    """Base class for adapters. Subclasses set `adapter` and implement the methods."""

    adapter: ClassVar[str]
    display_name: ClassVar[str]
    default_settings: ClassVar[dict] = {}
    media: ClassVar[str] = "manga"  # "novel" for sources whose chapters are text

    def __init__(self, source_id: int, settings: dict, http: httpx.AsyncClient, limiter: RateLimiter):
        self.id = source_id
        self.settings = {**self.default_settings, **(settings or {})}
        self.http = http
        self.limiter = limiter

    async def popular(self, page: int) -> Page[SeriesSummary]:
        raise NotImplementedError

    async def latest(self, page: int) -> Page[SeriesSummary]:
        raise NotImplementedError

    async def search(self, query: str, page: int, filters: dict | None = None) -> Page[SeriesSummary]:
        raise NotImplementedError

    async def series(self, series_id: str) -> SeriesDetail:
        raise NotImplementedError

    async def chapters(self, series_id: str) -> list[ChapterInfo]:
        raise NotImplementedError

    async def pages(self, chapter_id: str) -> list[PageRef]:
        raise NotImplementedError

    async def chapter_text(self, chapter_id: str) -> str:
        """The HTML of a text chapter (novel sources only)."""
        raise SourceError("This source has no text chapters.")

    async def fetch_page(self, page: PageRef) -> bytes:
        """One image, with the source's headers."""
        error: Exception | None = None
        for url in (page.url, page.fallback_url):
            if not url:
                continue
            try:
                r = await self.http.get(url, headers=page.headers, timeout=60)
                r.raise_for_status()
                return r.content
            except httpx.HTTPError as e:
                error = e
        raise SourceError(f"Could not download a page ({_describe(error) if error else 'no address'}).")

    def allows_image(self, url: str) -> bool:
        """May the server fetch this cover address for browsers? Only the source's own image hosts."""
        parsed = urlparse(url)
        return parsed.scheme == "https" and parsed.hostname in getattr(self, "image_hosts", ())

    async def fetch_cover(self, url: str) -> bytes | None:
        try:
            r = await self.http.get(url, timeout=30)
            r.raise_for_status()
            return r.content
        except httpx.HTTPError:
            return None

    async def health(self) -> SourceHealth:
        try:
            await self.popular(1)
            return SourceHealth("ok")
        except SourceError as e:
            return SourceHealth("down", str(e))


def _describe(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    if isinstance(e, httpx.TimeoutException):
        return "timed out"
    if isinstance(e, httpx.ConnectError):
        return "could not connect"
    return type(e).__name__


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                             timeout=httpx.Timeout(30, connect=15),
                             limits=httpx.Limits(max_connections=20, max_keepalive_connections=10))
