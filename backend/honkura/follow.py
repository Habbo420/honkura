"""Followed series: check their sources for new chapters on a timer and download them (B4, D3).

Every few hours (admin setting, default 6) the checker asks each followed series' sources
for their chapter list. New chapters are added to the series and queued for download for
the people who follow it. A source that fails is noted on the series and in the source's
health; the other sources of the series are still asked (fallback), never silently swapped
in for downloads that already exist.
"""

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from . import appsettings
from .config import Settings
from .downloader import queue_downloads, sync_chapters
from .models import Chapter, LibraryEntry, Series, SeriesSource, User, utcnow
from .models import Source as SourceRow
from .sources.base import SourceError, new_client
from .sources.registry import make_adapter, record_health

log = logging.getLogger("honkura.follow")

TICK_SECONDS = 60  # how often the checker wakes up to see whether something is due


@dataclass
class CheckResult:
    new_chapters: int = 0
    queued: int = 0
    errors: list[str] = field(default_factory=list)


def followers(db: DbSession, series_id: int) -> list[User]:
    return list(db.scalars(select(User).join(LibraryEntry, LibraryEntry.user_id == User.id).where(
        LibraryEntry.series_id == series_id, LibraryEntry.follow_new_chapters.is_(True),
        User.disabled.is_(False))).all())


def check_series(db: DbSession, session_factory, series: Series, runner=None) -> CheckResult:
    """Ask every enabled source of the series for chapters; queue new ones for followers."""
    result = CheckResult()
    links = db.scalars(select(SeriesSource).where(SeriesSource.series_id == series.id)
                       .order_by(SeriesSource.priority)).all()
    created: list[Chapter] = []
    for link in links:
        row = db.get(SourceRow, link.source_id)
        if row is None or not row.enabled:
            link.last_checked_at = utcnow()  # not due again until the next round
            continue
        try:
            chapters = asyncio.run(_chapters(row, link.remote_id))
        except SourceError as e:
            record_health(session_factory, row.id, False, str(e))
            link.last_error = f"{row.name}: {e}"[:1000]
            link.last_checked_at = utcnow()
            result.errors.append(f"{row.name}: {e}")
            db.commit()
            continue
        record_health(session_factory, row.id, True)
        link.last_error = None
        result.new_chapters += sync_chapters(db, series, row.id, chapters, created=created)
        db.commit()

    if created and runner is not None:
        # Queue once, for the first follower who may download. Everyone shares the files.
        downloader = next((u for u in followers(db, series.id) if u.is_admin or u.can_download), None)
        if downloader is not None:
            result.queued = len(queue_downloads(db, downloader, series, created, runner))
    return result


async def _chapters(row: SourceRow, remote_id: str):
    async with new_client() as http:
        return await make_adapter(row, http).chapters(remote_id)


def due_series(db: DbSession, hours: float) -> list[int]:
    """Followed series with at least one source link not checked within `hours`."""
    cutoff = utcnow() - timedelta(hours=hours)
    followed = select(LibraryEntry.series_id).where(LibraryEntry.follow_new_chapters.is_(True),
                                                    LibraryEntry.series_id.is_not(None))
    rows = db.scalars(select(SeriesSource.series_id).where(
        SeriesSource.series_id.in_(followed),
        (SeriesSource.last_checked_at.is_(None)) | (SeriesSource.last_checked_at < cutoff),
    ).distinct()).all()
    return list(rows)


class FollowChecker:
    """Background thread that runs the scheduled checks."""

    def __init__(self, settings: Settings, session_factory, runner):
        self.settings = settings
        self.Session = session_factory
        self.runner = runner
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="follow-checker", daemon=True)
        self.running = False  # a round is in progress

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=10)

    def check_now(self) -> None:
        """Run a round soon, ignoring the timer (every followed series is checked)."""
        self._force = True
        self._wake.set()

    _force = False

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_round(force=self._force)
            except Exception:  # never let the checker die
                log.exception("New-chapter check failed")
            self._force = False
            self._wake.wait(TICK_SECONDS)
            self._wake.clear()

    def run_round(self, force: bool = False) -> int:
        """Check every due series. Returns how many series were checked."""
        with self.Session() as db:
            hours = appsettings.get(db, self.settings, "check_interval_hours")
            if not force and not hours:
                return 0
            ids = due_series(db, 0 if force else hours)
        if not ids:
            return 0
        self.running = True
        try:
            for series_id in ids:
                if self._stop.is_set():
                    break
                with self.Session() as db:
                    series = db.get(Series, series_id)
                    if series is None:
                        continue
                    result = check_series(db, self.Session, series, self.runner)
                    if result.new_chapters:
                        log.info("%s: %d new chapter(s), %d queued", series.title, result.new_chapters,
                                 result.queued)
        finally:
            self.running = False
        return len(ids)
