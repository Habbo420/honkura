"""Builds the per-user view of series and books: library grid items, unread counts,
facet counts for the browse panel. Shared by the library, series and book endpoints.

Everything is loaded with a handful of grouped queries and then filtered in Python.
That is fast enough for a home library (5,000 items is a few milliseconds) and much
simpler than one huge SQL query."""

from collections import Counter
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .files.naming import natural_key
from .models import Book, BookFile, Chapter, ChapterRead, FolderItem, LibraryEntry, Progress, Series


def cover_url(kind: str, item) -> str | None:
    if not item.cover_path:
        return None
    path = "series" if kind == "series" else "books"
    return f"/api/v1/{path}/{item.id}/cover?v={int(item.updated_at.timestamp())}"


def chapter_counts(db: DbSession, series_ids=None) -> dict[int, int]:
    q = select(Chapter.series_id, func.count()).where(Chapter.file_path.is_not(None)).group_by(Chapter.series_id)
    if series_ids is not None:
        q = q.where(Chapter.series_id.in_(series_ids))
    return dict(db.execute(q).all())


def read_counts(db: DbSession, user_id: int, series_ids=None) -> dict[int, int]:
    q = (select(Chapter.series_id, func.count())
         .join(ChapterRead, ChapterRead.chapter_id == Chapter.id)
         .where(ChapterRead.user_id == user_id, Chapter.file_path.is_not(None))
         .group_by(Chapter.series_id))
    if series_ids is not None:
        q = q.where(Chapter.series_id.in_(series_ids))
    return dict(db.execute(q).all())


def _last_read(db: DbSession, user_id: int, column) -> dict[int, datetime]:
    rows = db.execute(
        select(column, func.max(Progress.updated_at))
        .where(Progress.user_id == user_id, column.is_not(None)).group_by(column)
    ).all()
    # func.max bypasses the UTC type decorator, so convert here.
    from .models import UTCDateTime
    conv = UTCDateTime().process_result_value
    out = {}
    for key, value in rows:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        out[key] = conv(value, None)
    return out


def _book_percent(db: DbSession, user_id: int) -> dict[int, float | None]:
    rows = db.execute(
        select(Progress.book_id, Progress.percent, Progress.updated_at)
        .where(Progress.user_id == user_id, Progress.book_id.is_not(None))
    ).all()
    best: dict[int, tuple] = {}
    for book_id, percent, updated in rows:
        if book_id not in best or updated > best[book_id][1]:
            best[book_id] = (percent, updated)
    return {k: v[0] for k, v in best.items()}


def load_items(db: DbSession, user_id: int, scope: str = "library", kind: str | None = None) -> list[dict]:
    """All series and books the user can see in a scope, as LibraryItem dicts.
    scope 'library' = only the user's own library; 'all' = everything on the server."""
    entries = db.execute(
        select(LibraryEntry.series_id, LibraryEntry.book_id, LibraryEntry.added_at)
        .where(LibraryEntry.user_id == user_id)
    ).all()
    series_added = {s: a for s, b, a in entries if s is not None}
    book_added = {b: a for s, b, a in entries if b is not None}
    items: list[dict] = []

    if kind in (None, "series"):
        q = select(Series)
        if scope == "library":
            q = q.where(Series.id.in_(series_added.keys()))
        series = db.scalars(q).all()
        counts = chapter_counts(db)
        reads = read_counts(db, user_id)
        last = _last_read(db, user_id, Progress.series_id)
        for s in series:
            total = counts.get(s.id, 0)
            items.append(dict(
                kind="series", id=s.id, title=s.title, authors=[s.author] if s.author else [],
                cover_url=cover_url("series", s), tags=s.tags or [], language=s.language, status=s.status,
                formats=[("novel" if s.media == "novel" else "cbz")] if total else [], chapter_count=total, media=s.media,
                unread_count=max(0, total - reads.get(s.id, 0)),
                in_library=s.id in series_added, added_at=series_added.get(s.id, s.created_at),
                last_read_at=last.get(s.id), _alt=s.alt_titles or [],
            ))

    if kind in (None, "book"):
        q = select(Book)
        if scope == "library":
            q = q.where(Book.id.in_(book_added.keys()))
        books = db.scalars(q).all()
        formats: dict[int, list[str]] = {}
        for book_id, fmt in db.execute(select(BookFile.book_id, BookFile.format)).all():
            formats.setdefault(book_id, []).append(fmt)
        last = _last_read(db, user_id, Progress.book_id)
        percent = _book_percent(db, user_id)
        for b in books:
            items.append(dict(
                kind="book", id=b.id, title=b.title, authors=b.authors or [],
                cover_url=cover_url("book", b), tags=b.tags or [], language=b.language,
                series_name=b.series_name, series_index=b.series_index, publisher=b.publisher, rating=b.rating,
                formats=sorted(formats.get(b.id, [])), progress_percent=percent.get(b.id),
                in_library=b.id in book_added, added_at=book_added.get(b.id, b.created_at),
                last_read_at=last.get(b.id), _alt=[],
            ))
    return items


def folder_members(db: DbSession, folder_id: int) -> set[tuple[str, int]]:
    rows = db.execute(select(FolderItem.series_id, FolderItem.book_id).where(FolderItem.folder_id == folder_id)).all()
    return {("series", s) if s is not None else ("book", b) for s, b in rows}


def filter_items(items: list[dict], *, q: str | None = None, author: str | None = None, tag: str | None = None,
                 series: str | None = None, fmt: str | None = None, language: str | None = None,
                 publisher: str | None = None, rating: int | None = None, unread: bool | None = None,
                 members: set[tuple[str, int]] | None = None) -> list[dict]:
    """Search (title, alternative titles, author, tags) and browse-panel filters."""
    words = q.casefold().split() if q else []

    def keep(it: dict) -> bool:
        if members is not None and (it["kind"], it["id"]) not in members:
            return False
        if words:
            hay = " ".join([it["title"], *it["_alt"], *it["authors"], *it["tags"],
                            it.get("series_name") or ""]).casefold()
            if not all(w in hay for w in words):
                return False
        if author and author.casefold() not in (a.casefold() for a in it["authors"]):
            return False
        if tag and tag.casefold() not in (t.casefold() for t in it["tags"]):
            return False
        if series and (it.get("series_name") or "").casefold() != series.casefold():
            return False
        if fmt and fmt.lower() not in it["formats"]:
            return False
        if language and (it["language"] or "").lower() != language.lower():
            return False
        if publisher and (it.get("publisher") or "").casefold() != publisher.casefold():
            return False
        if rating is not None and it.get("rating") != rating:
            return False
        if unread is not None:
            has_unread = it["unread_count"] > 0 if it["kind"] == "series" else not it["progress_percent"]
            if has_unread != unread:
                return False
        return True

    return [it for it in items if keep(it)]



def _ts(value: datetime | None) -> float:
    return value.timestamp() if value else float("-inf")


def sort_items(items: list[dict], sort: str, order: str | None) -> list[dict]:
    descending = (order == "desc") if order else sort in ("recently_read", "recently_added")
    if sort == "recently_read":
        key = lambda it: (_ts(it["last_read_at"]), natural_key(it["title"]))  # noqa: E731
    elif sort == "recently_added":
        key = lambda it: (_ts(it["added_at"]), natural_key(it["title"]))  # noqa: E731
    elif sort == "author":
        key = lambda it: (natural_key(it["authors"][0]) if it["authors"] else [], natural_key(it["title"]))  # noqa: E731
    else:
        key = lambda it: (natural_key(it["title"]), it.get("series_index") or 0)  # noqa: E731
    return sorted(items, key=key, reverse=descending)


def facets(items: list[dict]) -> dict:
    authors, series, tags, formats, languages, publishers, ratings = (Counter() for _ in range(7))
    for it in items:
        authors.update(set(it["authors"]))
        tags.update(set(it["tags"]))
        formats.update(set(it["formats"]))
        if it.get("series_name"):
            series[it["series_name"]] += 1
        if it["language"]:
            languages[it["language"]] += 1
        if it.get("publisher"):
            publishers[it["publisher"]] += 1
        if it.get("rating") is not None:
            ratings[str(it["rating"])] += 1

    def out(c: Counter):
        return [{"value": v, "count": n} for v, n in sorted(c.items(), key=lambda kv: natural_key(kv[0]))]

    return dict(authors=out(authors), series=out(series), tags=out(tags), formats=out(formats),
                languages=out(languages), publishers=out(publishers), ratings=out(ratings))
