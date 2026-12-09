"""A source that lives in memory, so download tests never touch the internet."""

import asyncio
from typing import ClassVar

from honkura.sources.base import ChapterInfo, Page, PageRef, SeriesDetail, SeriesSummary, Source, SourceError

from . import samples


class FakeState:
    def __init__(self):
        self.reset()

    def reset(self):
        self.series = {
            "s1": {"title": "Fake Saga", "chapters": [("c1", 1.0), ("c2", 2.0), ("c3", 3.0)], "pages": 4},
            "s2": {"title": "Other Tale", "chapters": [("o1", 1.0)], "pages": 2},
        }
        self.fail_pages = 0  # this many page downloads fail before they start working
        self.always_fail = False
        self.page_delay = 0.0
        self.bad_image = False
        self.calls = 0
        self.down: set[int] = set()  # source ids that fail every call


STATE = FakeState()


class FakeSource(Source):
    adapter: ClassVar[str] = "fake"
    display_name: ClassVar[str] = "Fake"
    image_hosts: ClassVar[tuple[str, ...]] = ("img.fake.test",)
    default_settings: ClassVar[dict] = {"languages": ["en"]}

    def _summary(self, rid):
        return SeriesSummary(remote_id=rid, title=STATE.series[rid]["title"], cover_url=None, author="Fake Author")

    def _check_down(self):
        if self.id in STATE.down:
            raise SourceError(f"Fake source {self.id} is down.")

    async def popular(self, page):
        self._check_down()
        if STATE.always_fail:
            raise SourceError("Fake source is down.")
        return Page([self._summary(r) for r in STATE.series], False)

    async def latest(self, page):
        return await self.popular(page)

    async def search(self, query, page, filters=None):
        self._check_down()
        if STATE.always_fail:
            raise SourceError("Fake source is down.")
        return Page([self._summary(r) for r, s in STATE.series.items() if query.lower() in s["title"].lower()], False)

    async def series(self, series_id):
        if series_id not in STATE.series:
            raise SourceError("No such series.")
        s = STATE.series[series_id]
        return SeriesDetail(remote_id=series_id, title=s["title"], author="Fake Author", summary="A fake.",
                            status="ongoing", tags=["Action"], language="en",
                            cover_url="https://img.fake.test/cover.jpg")

    async def chapters(self, series_id):
        self._check_down()
        s = STATE.series[series_id]
        return [ChapterInfo(remote_id=rid, number=n, language="en", group="Fake Group", page_count=s["pages"])
                for rid, n in s["chapters"]]

    async def pages(self, chapter_id):
        for s in STATE.series.values():
            if any(rid == chapter_id for rid, _ in s["chapters"]):
                return [PageRef(url=f"https://img.fake.test/{chapter_id}/{i}.png") for i in range(s["pages"])]
        raise SourceError("No such chapter.")

    async def fetch_page(self, page):
        STATE.calls += 1
        self._check_down()
        if STATE.page_delay:
            await asyncio.sleep(STATE.page_delay)
        if STATE.always_fail:
            raise SourceError("Could not download a page (HTTP 503).")
        if STATE.fail_pages > 0:
            STATE.fail_pages -= 1
            raise SourceError("Could not download a page (timed out).")
        if STATE.bad_image:
            return b"<html>not an image</html>"
        return samples.image("purple")

    async def fetch_cover(self, url):
        return samples.image("orange")
