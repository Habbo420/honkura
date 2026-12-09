"""Which adapters exist, one rate limiter per source, and source health bookkeeping."""

import threading

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..errors import ApiError
from ..models import Source as SourceRow
from ..models import utcnow
from .base import RateLimiter, Source
from .mangadex import MangaDexSource
from .novel import NovelSource
from .suwayomi import SuwayomiSource

ADAPTERS: dict[str, type[Source]] = {MangaDexSource.adapter: MangaDexSource, SuwayomiSource.adapter: SuwayomiSource,
                                    NovelSource.adapter: NovelSource}

# Three failures in a row mark a source degraded (shown as a warning on Browse).
DEGRADED_AFTER = 3

_limiters: dict[int, RateLimiter] = {}
_lock = threading.Lock()


def limiter_for(source_id: int) -> RateLimiter:
    with _lock:
        if source_id not in _limiters:
            _limiters[source_id] = RateLimiter(rate=4, per=1.0)  # polite default: 4 requests a second
        return _limiters[source_id]


def make_adapter(row: SourceRow, http: httpx.AsyncClient) -> Source:
    cls = ADAPTERS.get(row.adapter)
    if cls is None:
        raise ApiError(409, "unknown_adapter", f"This server has no adapter called {row.adapter!r}.")
    return cls(row.id, row.settings or {}, http, limiter_for(row.id))


def ensure_default_sources(db: DbSession) -> None:
    """MangaDex (official API) is the one source Honkura ships with."""
    if db.scalar(select(SourceRow.id).where(SourceRow.adapter == MangaDexSource.adapter)) is None:
        db.add(SourceRow(adapter=MangaDexSource.adapter, name=MangaDexSource.display_name, enabled=True,
                         position=0, settings=dict(MangaDexSource.default_settings)))
        db.commit()


_health_lock = threading.Lock()


def record_health(session_factory, source_id: int, ok: bool, error: str | None = None) -> None:
    """Remember whether the last call to a source worked. Several download workers report at once,
    so the read-then-write is done one at a time (otherwise two failures can count as one)."""
    with _health_lock, session_factory() as db:
        row = db.get(SourceRow, source_id)
        if row is None:
            return
        now = utcnow()
        if ok:
            row.fail_count = 0
            row.health = "ok"
            row.last_ok_at = now
        else:
            row.fail_count = (row.fail_count or 0) + 1
            row.last_error = (error or "Unknown error")[:1000]
            row.last_error_at = now
            if row.fail_count >= DEGRADED_AFTER:
                row.health = "degraded"
        db.commit()
