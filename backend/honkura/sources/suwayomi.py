"""Suwayomi-Server: runs Mihon-style extensions, and Honkura talks to it through its GraphQL API.

Suwayomi is only an engine behind the adapter contract: users never see its own web UI.
One extension can bring many sources (often one per language). An admin picks which of
them appear in Browse; each becomes a normal Honkura source with adapter "suwayomi" and
settings {"remote_source": "<Suwayomi source id>", "lang": "en"}.

Remote ids are Suwayomi's own manga and chapter ids, so keep Suwayomi's data volume:
a fresh Suwayomi gives new ids and series have to be added again.
"""

import base64
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar
from urllib.parse import urlparse

import httpx

from .base import ChapterInfo, Page, PageRef, SeriesDetail, SeriesSummary, Source, SourceError, _describe

TIMEOUT = httpx.Timeout(90, connect=10)  # Suwayomi waits for the website behind the extension
STATUS = {"ONGOING": "ongoing", "COMPLETED": "completed", "CANCELLED": "cancelled", "ON_HIATUS": "hiatus",
          "PUBLISHING_FINISHED": "completed", "LICENSED": "licensed"}
# Not real languages: chapters from these sources get no language.
NO_LANGUAGE = {"all", "other", "localsourcelang", "multi"}


@dataclass
class Connection:
    url: str = ""
    username: str = ""
    password: str = ""


_conn = Connection()
_token: dict[str, str] = {}  # cached login token, for Suwayomi's "UI login" mode
_lock = threading.Lock()


def configure(url: str, username: str = "", password: str = "") -> None:
    """Called at start-up and whenever an admin changes the Suwayomi settings."""
    global _conn
    with _lock:
        _conn = Connection(url.rstrip("/"), username, password)
        _token.clear()


def configure_from_settings(db, settings) -> None:
    from .. import appsettings
    sw = appsettings.get(db, settings, "suwayomi")
    configure(sw["url"], sw["username"], sw["password"])


def connection() -> Connection:
    return _conn


class SuwayomiClient:
    """GraphQL and image calls to Suwayomi, with its login if it has one."""

    def __init__(self, http: httpx.AsyncClient, conn: Connection | None = None):
        self.http = http
        self.conn = conn or _conn

    def _headers(self) -> dict[str, str]:
        c = self.conn
        if not c.username:
            return {}
        if token := _token.get(c.url):
            return {"Authorization": f"Bearer {token}"}
        raw = base64.b64encode(f"{c.username}:{c.password}".encode()).decode()
        return {"Authorization": f"Basic {raw}"}

    def _require_url(self) -> str:
        if not self.conn.url:
            raise SourceError("Suwayomi is not set up. An admin can add its address in Settings.")
        return self.conn.url

    async def _post(self, query: str, variables: dict) -> httpx.Response:
        try:
            return await self.http.post(f"{self._require_url()}/api/graphql", headers=self._headers(),
                                        json={"query": query, "variables": variables}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise SourceError(f"Could not reach Suwayomi ({_describe(e)}).") from e

    async def gql(self, query: str, variables: dict | None = None) -> dict:
        r = await self._post(query, variables or {})
        if r.status_code == 401 and self.conn.username and not _token.get(self.conn.url):
            await self._login()
            r = await self._post(query, variables or {})
        if r.status_code == 401:
            raise SourceError("Suwayomi refused the login. Check the user name and password in Settings.")
        try:
            body = r.json()
        except ValueError:
            raise SourceError(f"Suwayomi gave an unexpected answer (HTTP {r.status_code}).") from None
        if body.get("errors"):
            raise SourceError(_clean_error(body["errors"][0].get("message", "unknown error")))
        if r.status_code >= 400 or body.get("data") is None:
            raise SourceError(f"Suwayomi gave an unexpected answer (HTTP {r.status_code}).")
        return body["data"]

    async def _login(self) -> None:
        """Suwayomi's "UI login" mode wants a token instead of a plain password on every call."""
        try:
            r = await self.http.post(f"{self.conn.url}/api/graphql", timeout=TIMEOUT, json={
                "query": "mutation($u:String!,$p:String!){login(input:{username:$u,password:$p}){accessToken}}",
                "variables": {"u": self.conn.username, "p": self.conn.password}})
            token = r.json()["data"]["login"]["accessToken"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return
        with _lock:
            _token[self.conn.url] = token

    def absolute(self, path: str) -> str:
        return f"{self._require_url()}{path}" if path.startswith("/") else path

    async def get_bytes(self, path: str) -> bytes:
        try:
            r = await self.http.get(self.absolute(path), headers=self._headers(), timeout=TIMEOUT)
            if r.status_code == 401 and self.conn.username and not _token.get(self.conn.url):
                await self._login()
                r = await self.http.get(self.absolute(path), headers=self._headers(), timeout=TIMEOUT)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise SourceError(f"Could not download from Suwayomi ({_describe(e)}).") from e
        return r.content


def _clean_error(message: str) -> str:
    # Suwayomi passes on the extension's own exception text; keep it short and readable.
    message = message.replace("java.lang.Exception: ", "").replace("java.io.IOException: ", "").strip()
    return f"The source said: {message[:300]}" if message else "The source failed."


def is_suwayomi_path(url: str) -> bool:
    """Covers and icons Suwayomi serves itself (relative paths)."""
    path = urlparse(url).path if url.startswith("/") else ""
    return path.startswith(("/api/v1/manga/", "/api/v1/extension/icon/")) and ".." not in path


MANGA_FIELDS = "id title thumbnailUrl author artist status description genre realUrl"


class SuwayomiSource(Source):
    adapter: ClassVar[str] = "suwayomi"
    display_name: ClassVar[str] = "Suwayomi"
    default_settings: ClassVar[dict] = {"remote_source": "", "lang": ""}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = SuwayomiClient(self.http)

    @property
    def remote_source(self) -> str:
        rs = str(self.settings.get("remote_source") or "")
        if not rs:
            raise SourceError("This source is missing its Suwayomi source id.")
        return rs

    @property
    def language(self) -> str:
        lang = (self.settings.get("lang") or "").lower()
        return "" if lang in NO_LANGUAGE else lang

    def allows_image(self, url: str) -> bool:
        return is_suwayomi_path(url)

    async def _gql(self, query: str, variables: dict) -> dict:
        await self.limiter.wait()
        return await self.client.gql(query, variables)

    async def _browse(self, kind: str, page: int, query: str | None = None) -> Page[SeriesSummary]:
        data = await self._gql(
            "mutation($s:LongString!,$t:FetchSourceMangaType!,$p:Int!,$q:String){fetchSourceManga("
            "input:{source:$s,type:$t,page:$p,query:$q}){hasNextPage mangas{%s}}}" % MANGA_FIELDS,
            {"s": self.remote_source, "t": kind, "p": page, "q": query})
        result = data["fetchSourceManga"]
        return Page([SeriesSummary(remote_id=str(m["id"]), title=m["title"], cover_url=m.get("thumbnailUrl"),
                                   author=m.get("author") or m.get("artist"), status=STATUS.get(m.get("status")))
                     for m in result["mangas"]], bool(result["hasNextPage"]))

    async def popular(self, page: int) -> Page[SeriesSummary]:
        return await self._browse("POPULAR", page)

    async def latest(self, page: int) -> Page[SeriesSummary]:
        return await self._browse("LATEST", page)

    async def search(self, query: str, page: int, filters: dict | None = None) -> Page[SeriesSummary]:
        return await self._browse("SEARCH", page, query)

    def _manga_id(self, series_id: str) -> int:
        try:
            return int(series_id)
        except ValueError:
            raise SourceError("Not a Suwayomi series id.") from None

    async def series(self, series_id: str) -> SeriesDetail:
        data = await self._gql(
            "mutation($id:Int!){fetchMangaAndChapters(input:{id:$id,fetchManga:true,fetchChapters:false})"
            "{manga{%s sourceId}}}" % MANGA_FIELDS, {"id": self._manga_id(series_id)})
        m = data["fetchMangaAndChapters"]["manga"]
        if str(m.get("sourceId")) != self.remote_source:
            raise SourceError("That series belongs to a different source.")
        authors = [a for a in dict.fromkeys([m.get("author"), m.get("artist")]) if a]
        return SeriesDetail(remote_id=str(m["id"]), title=m["title"], author=", ".join(authors) or None,
                            summary=m.get("description"), status=STATUS.get(m.get("status")),
                            tags=m.get("genre") or [], cover_url=m.get("thumbnailUrl"),
                            language=self.language or None, url=m.get("realUrl"))

    async def chapters(self, series_id: str) -> list[ChapterInfo]:
        data = await self._gql(
            "mutation($id:Int!){fetchMangaAndChapters(input:{id:$id,fetchManga:false,fetchChapters:true})"
            "{chapters{id chapterNumber name scanlator uploadDate pageCount sourceOrder}}}",
            {"id": self._manga_id(series_id)})
        out = []
        for c in data["fetchMangaAndChapters"]["chapters"]:
            number = float(c["chapterNumber"])
            if number < 0:  # the extension couldn't tell (often a one-shot)
                number = 0.0
            uploaded = int(c.get("uploadDate") or 0)
            out.append(ChapterInfo(
                remote_id=str(c["id"]), number=number, title=c.get("name") or None, language=self.language,
                group=c.get("scanlator") or None,
                page_count=c["pageCount"] if (c.get("pageCount") or 0) > 0 else None,
                published_at=datetime.fromtimestamp(uploaded / 1000, UTC) if uploaded > 0 else None))
        out.sort(key=lambda c: c.number)
        return out

    async def pages(self, chapter_id: str) -> list[PageRef]:
        try:
            cid = int(chapter_id)
        except ValueError:
            raise SourceError("Not a Suwayomi chapter id.") from None
        data = await self._gql("mutation($c:Int!){fetchChapterPages(input:{chapterId:$c}){pages}}", {"c": cid})
        pages = data["fetchChapterPages"]["pages"]
        if not pages:
            raise SourceError("The source has no pages for this chapter.")
        return [PageRef(url=p) for p in pages]

    async def fetch_page(self, page: PageRef) -> bytes:
        return await self.client.get_bytes(page.url)

    async def fetch_cover(self, url: str) -> bytes | None:
        try:
            return await self.client.get_bytes(url)
        except SourceError:
            return None
