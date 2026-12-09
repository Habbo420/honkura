"""MangaDex, through its official public API (https://api.mangadex.org).

Chapters that MangaDex only links to elsewhere (for example official MangaPlus
releases) or that are marked unavailable are left out: they can't be downloaded."""

from datetime import datetime
from typing import ClassVar

import httpx

from .base import (
    ChapterInfo,
    Page,
    PageRef,
    RateLimiter,
    SeriesDetail,
    SeriesSummary,
    Source,
    SourceError,
    _describe,
)

API = "https://api.mangadex.org"
COVERS = "https://uploads.mangadex.org/covers"
PAGE_SIZE = 30
MAX_OFFSET = 10_000  # MangaDex refuses offset + limit beyond this


def _pick(langs: dict | None, prefer: list[str]) -> str | None:
    if not langs:
        return None
    for lang in [*prefer, "en"]:
        if langs.get(lang):
            return langs[lang]
    return next(iter(langs.values()), None)


class MangaDexSource(Source):
    adapter: ClassVar[str] = "mangadex"
    display_name: ClassVar[str] = "MangaDex"
    image_hosts: ClassVar[tuple[str, ...]] = ("uploads.mangadex.org",)
    default_settings: ClassVar[dict] = {
        "languages": ["en"],  # chapter languages to show and download
        "content_ratings": ["safe", "suggestive"],  # also possible: "erotica", "pornographic"
        "data_saver": False,  # smaller, lower quality images
    }
    # The at-home endpoint (which tells us where a chapter's images are) allows 40 calls a minute.
    _at_home_limiter = RateLimiter(rate=1, per=1.6)

    @property
    def languages(self) -> list[str]:
        return [lang for lang in self.settings.get("languages") or ["en"] if lang]

    async def _get(self, path: str, params: dict | list | None = None, limiter: RateLimiter | None = None) -> dict:
        await (limiter or self.limiter).wait()
        try:
            r = await self.http.get(f"{API}{path}", params=params)
        except httpx.HTTPError as e:
            raise SourceError(f"Could not reach MangaDex ({_describe(e)}).") from e
        if r.status_code == 404:
            raise SourceError("MangaDex says this no longer exists.")
        if r.status_code == 429:
            raise SourceError("MangaDex says too many requests. Try again in a minute.")
        if r.status_code >= 400:
            raise SourceError(f"MangaDex answered with an error (HTTP {r.status_code}).")
        try:
            data = r.json()
        except ValueError as e:
            raise SourceError("MangaDex sent an unreadable answer.") from e
        if data.get("result") == "error":
            detail = (data.get("errors") or [{}])[0].get("detail") or "unknown error"
            raise SourceError(f"MangaDex error: {detail}")
        return data

    # ---------- listing ----------

    def _list_params(self, page: int, order: tuple[str, str]) -> list[tuple[str, str | int]]:
        offset = (max(1, page) - 1) * PAGE_SIZE
        params: list[tuple[str, str | int]] = [
            ("limit", PAGE_SIZE), ("offset", offset), (f"order[{order[0]}]", order[1]),
            ("includes[]", "cover_art"), ("includes[]", "author"), ("hasAvailableChapters", "true"),
        ]
        params += [("availableTranslatedLanguage[]", lang) for lang in self.languages]
        params += [("contentRating[]", r) for r in self.settings.get("content_ratings") or ["safe"]]
        return params

    async def _list(self, params: list) -> Page[SeriesSummary]:
        offset = next(int(v) for k, v in params if k == "offset")
        if offset + PAGE_SIZE > MAX_OFFSET:
            return Page([], False)
        data = await self._get("/manga", params)
        items = [self._summary(m) for m in data.get("data", [])]
        total = data.get("total", 0)
        return Page(items, offset + PAGE_SIZE < min(total, MAX_OFFSET))

    async def popular(self, page: int) -> Page[SeriesSummary]:
        return await self._list(self._list_params(page, ("followedCount", "desc")))

    async def latest(self, page: int) -> Page[SeriesSummary]:
        return await self._list(self._list_params(page, ("latestUploadedChapter", "desc")))

    async def search(self, query: str, page: int, filters: dict | None = None) -> Page[SeriesSummary]:
        params = self._list_params(page, ("relevance", "desc"))
        params.append(("title", query))
        return await self._list(params)

    # ---------- one series ----------

    def _title(self, attrs: dict) -> str:
        prefer = self.languages
        title = attrs.get("title") or {}
        if any(title.get(lang) for lang in [*prefer, "en"]):
            return _pick(title, prefer)
        # Main title is in another language (often romanised); look for a translated one.
        for alt in attrs.get("altTitles") or []:
            for lang in [*prefer, "en"]:
                if alt.get(lang):
                    return alt[lang]
        return _pick(title, prefer) or "Untitled"

    def _cover(self, manga: dict, size: str | None) -> str | None:
        rel = next((r for r in manga.get("relationships", []) if r["type"] == "cover_art" and r.get("attributes")), None)
        if not rel:
            return None
        url = f"{COVERS}/{manga['id']}/{rel['attributes']['fileName']}"
        return f"{url}.{size}.jpg" if size else url

    @staticmethod
    def _people(manga: dict, *types: str) -> str | None:
        names = []
        for r in manga.get("relationships", []):
            name = (r.get("attributes") or {}).get("name")
            if r["type"] in types and name and name not in names:
                names.append(name)
        return ", ".join(names) or None

    def _summary(self, m: dict) -> SeriesSummary:
        attrs = m["attributes"]
        return SeriesSummary(remote_id=m["id"], title=self._title(attrs), cover_url=self._cover(m, "256"),
                             author=self._people(m, "author"), status=attrs.get("status"))

    async def series(self, series_id: str) -> SeriesDetail:
        data = await self._get(f"/manga/{series_id}", [("includes[]", "cover_art"), ("includes[]", "author"),
                                                        ("includes[]", "artist")])
        m = data["data"]
        attrs = m["attributes"]
        title = self._title(attrs)
        alts = []
        for alt in attrs.get("altTitles") or []:
            for value in alt.values():
                if value and value != title and value not in alts:
                    alts.append(value)
        main = _pick(attrs.get("title"), self.languages)
        if main and main != title and main not in alts:
            alts.insert(0, main)
        tags = [_pick(t["attributes"]["name"], self.languages) for t in attrs.get("tags", [])]
        return SeriesDetail(
            remote_id=m["id"], title=title, alt_titles=alts[:20], author=self._people(m, "author", "artist"),
            summary=(_pick(attrs.get("description"), self.languages) or None), status=attrs.get("status"),
            tags=[t for t in tags if t], cover_url=self._cover(m, "512"),
            language=self.languages[0] if self.languages else None, url=f"https://mangadex.org/title/{m['id']}",
        )

    async def chapters(self, series_id: str) -> list[ChapterInfo]:
        out: list[ChapterInfo] = []
        seen: set[tuple[float, str]] = set()
        offset = 0
        while offset < MAX_OFFSET:
            params: list[tuple[str, str | int]] = [
                ("limit", 500), ("offset", offset), ("order[volume]", "asc"), ("order[chapter]", "asc"),
                ("includeExternalUrl", 0), ("includeEmptyPages", 0), ("includeFuturePublishAt", 0),
                ("includes[]", "scanlation_group"),
            ]
            params += [("translatedLanguage[]", lang) for lang in self.languages]
            params += [("contentRating[]", r) for r in ("safe", "suggestive", "erotica", "pornographic")]
            data = await self._get(f"/manga/{series_id}/feed", params)
            for ch in data.get("data", []):
                a = ch["attributes"]
                if a.get("externalUrl") or a.get("isUnavailable") or not a.get("pages"):
                    continue
                try:
                    number = float(a["chapter"]) if a.get("chapter") not in (None, "") else 0.0
                except ValueError:
                    continue
                language = (a.get("translatedLanguage") or "").lower()
                if (number, language) in seen:
                    continue  # several groups translated the same chapter; keep the first
                seen.add((number, language))
                published = None
                if a.get("publishAt"):
                    try:
                        published = datetime.fromisoformat(a["publishAt"])
                    except ValueError:
                        pass
                out.append(ChapterInfo(
                    remote_id=ch["id"], number=number, title=a.get("title") or None, language=language,
                    volume=a.get("volume"), group=self._people(ch, "scanlation_group"),
                    page_count=a.get("pages"), published_at=published,
                ))
            offset += 500
            if offset >= data.get("total", 0):
                break
        out.sort(key=lambda c: (c.number, c.language))
        return out

    async def pages(self, chapter_id: str) -> list[PageRef]:
        data = await self._get(f"/at-home/server/{chapter_id}", limiter=self._at_home_limiter)
        base = data["baseUrl"]
        ch = data["chapter"]
        saver = bool(self.settings.get("data_saver"))
        files = ch["dataSaver"] if saver else ch["data"]
        folder = "data-saver" if saver else "data"
        if not files:
            raise SourceError("MangaDex has no pages for this chapter.")
        # If a MangaDex@Home server fails, the main uploads server has the same files.
        return [PageRef(url=f"{base}/{folder}/{ch['hash']}/{f}",
                        fallback_url=f"https://uploads.mangadex.org/{folder}/{ch['hash']}/{f}") for f in files]
