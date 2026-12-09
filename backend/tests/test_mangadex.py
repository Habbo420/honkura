"""MangaDex adapter against recorded-shape answers (no internet). A live check runs only
with HONKURA_LIVE=1."""

import asyncio
import os

import httpx
import pytest

from honkura.sources.base import RateLimiter, SourceError
from honkura.sources.mangadex import MangaDexSource

MANGA = {
    "id": "m1", "type": "manga",
    "attributes": {
        "title": {"ko-ro": "Na Honjaman"}, "altTitles": [{"ko": "나 혼자만"}, {"en": "Alone Up"}],
        "description": {"en": "A hunter story."}, "status": "completed",
        "tags": [{"attributes": {"name": {"en": "Action"}}}, {"attributes": {"name": {"en": "Fantasy"}}}],
    },
    "relationships": [
        {"type": "author", "attributes": {"name": "Writer A"}},
        {"type": "artist", "attributes": {"name": "Artist B"}},
        {"type": "cover_art", "attributes": {"fileName": "cover.png"}},
    ],
}


def chapter(cid, number, lang="en", pages=10, external=None, unavailable=False, group="Group X"):
    return {"id": cid, "attributes": {"chapter": number, "title": None, "translatedLanguage": lang, "volume": "1",
                                      "externalUrl": external, "isUnavailable": unavailable, "pages": pages,
                                      "publishAt": "2023-10-31T16:26:57+00:00"},
            "relationships": [{"type": "scanlation_group", "attributes": {"name": group}}]}


FEED = [
    chapter("a", "1"), chapter("b", "1", group="Group Y"),  # same chapter twice: keep the first
    chapter("c", "2", external="https://mangaplus.example/2", pages=0),  # official site only: skip
    chapter("d", "3", unavailable=True),  # skip
    chapter("e", "3.5"), chapter("f", None),  # oneshot = 0
]


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/manga":
        assert request.url.params.get_list("contentRating[]") == ["safe", "suggestive"]
        return httpx.Response(200, json={"result": "ok", "data": [MANGA], "total": 45})
    if path == "/manga/m1":
        return httpx.Response(200, json={"result": "ok", "data": MANGA})
    if path == "/manga/m1/feed":
        return httpx.Response(200, json={"result": "ok", "data": FEED, "total": len(FEED)})
    if path == "/at-home/server/a":
        return httpx.Response(200, json={"result": "ok", "baseUrl": "https://node.example",
                                         "chapter": {"hash": "h", "data": ["1.png", "2.png"], "dataSaver": ["1.jpg"]}})
    if path == "/manga/gone":
        return httpx.Response(404, json={"result": "error", "errors": [{"detail": "not found"}]})
    if path == "/manga/busy":
        return httpx.Response(429, json={"result": "error"})
    return httpx.Response(500)


def make(settings=None):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return MangaDexSource(1, settings or {}, http, RateLimiter(100, 1))


def run(coro):
    return asyncio.run(coro)


def test_list_picks_readable_title_and_pages():
    page = run(make().popular(1))
    assert page.has_next is True  # 45 results, 30 a page
    s = page.items[0]
    assert s.title == "Alone Up"  # main title is romanised Korean; the English alt title wins
    assert s.cover_url == "https://uploads.mangadex.org/covers/m1/cover.png.256.jpg"
    assert s.author == "Writer A"
    assert run(make().popular(2)).has_next is False


def test_series_detail():
    d = run(make().series("m1"))
    assert d.title == "Alone Up" and "Na Honjaman" in d.alt_titles
    assert d.author == "Writer A, Artist B" and d.tags == ["Action", "Fantasy"]
    assert d.summary == "A hunter story." and d.status == "completed"
    assert d.url == "https://mangadex.org/title/m1"


def test_chapters_skip_external_unavailable_and_duplicates():
    chapters = run(make().chapters("m1"))
    assert [(c.remote_id, c.number) for c in chapters] == [("f", 0.0), ("a", 1.0), ("e", 3.5)]
    assert chapters[1].group == "Group X" and chapters[1].page_count == 10 and chapters[1].language == "en"


def test_pages_and_data_saver():
    refs = run(make().pages("a"))
    assert [r.url for r in refs] == ["https://node.example/data/h/1.png", "https://node.example/data/h/2.png"]
    assert refs[0].fallback_url == "https://uploads.mangadex.org/data/h/1.png"
    saver = run(make({"data_saver": True}).pages("a"))
    assert [r.url for r in saver] == ["https://node.example/data-saver/h/1.jpg"]


def test_errors_are_readable():
    with pytest.raises(SourceError, match="no longer exists"):
        run(make().series("gone"))
    with pytest.raises(SourceError, match="too many requests"):
        run(make().series("busy"))


def test_rate_limiter_spaces_calls():
    import time
    limiter = RateLimiter(rate=10, per=1)

    async def many():
        start = time.monotonic()
        for _ in range(5):
            await limiter.wait()
        return time.monotonic() - start

    assert run(many()) >= 0.38  # 5 calls at 10/s: at least 4 gaps of 0.1 s


@pytest.mark.skipif(os.environ.get("HONKURA_LIVE") != "1", reason="set HONKURA_LIVE=1 to call the real MangaDex")
def test_live_mangadex():
    from honkura.sources.base import new_client

    async def go():
        async with new_client() as http:
            md = MangaDexSource(1, {}, http, RateLimiter(4, 1))
            latest = await md.latest(1)
            assert latest.items
            for item in latest.items[:5]:
                chapters = await md.chapters(item.remote_id)
                if chapters:
                    refs = await md.pages(chapters[0].remote_id)
                    data = await md.fetch_page(refs[0])
                    assert len(data) > 1000
                    return item.title, len(chapters), len(refs)
            raise AssertionError("no readable chapters in the first 5 latest series")

    print(run(go()))
