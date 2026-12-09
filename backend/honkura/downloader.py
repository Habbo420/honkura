"""Bring series and chapters from a source into the library, and the 'download' job.

Download pipeline (one job per chapter):
  pages() -> fetch_page() for each page, a few at a time, each retried with backoff
  -> check every page is a real image -> write a CBZ with ComicInfo.xml in data/tmp
  -> move it into the series folder in one step -> mark the chapter downloaded.
"""

import asyncio
import os
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .files.comics import comicinfo_xml, sniff_image, write_cbz
from .files.covers import save_cover
from .files.naming import chapter_filename, format_number, safe_name
from .files.novelhtml import clean_html
from .jobs import JobContext, JobFailed, JobStopped
from .models import Chapter, ChapterSource, Job, LibraryEntry, Series, SeriesSource, Source as SourceRow, User, utcnow
from .sources.base import ChapterInfo, SeriesDetail, SourceError, new_client
from .sources.registry import make_adapter, record_health

PAGE_WORKERS = 4
ATTEMPTS = 3  # per page, with 1 s, 2 s, 4 s waits in between


# ---------- linking a source series into the library ----------


def find_linked_series(db: DbSession, source_id: int, remote_id: str) -> Series | None:
    link = db.scalar(select(SeriesSource).where(SeriesSource.source_id == source_id,
                                                SeriesSource.remote_id == remote_id))
    return db.get(Series, link.series_id) if link else None


def add_series(db: DbSession, settings: Settings, source: SourceRow, detail: SeriesDetail,
               chapters: list[ChapterInfo], cover: bytes | None, user: User, library: bool = True) -> Series:
    """Create (or reuse) the series, link it to the source, store its chapter list,
    and (unless library=False, used for reading without adding) put it in the user's library.
    Nothing is downloaded yet."""
    series = find_linked_series(db, source.id, detail.remote_id)
    if series is None:
        # Same title already on the server (for example uploaded by hand)? Link that one.
        series = db.scalar(select(Series).where(func.lower(Series.title) == detail.title.lower()))
    if series is None:
        from .importer import _unique_folder
        from .sources.registry import ADAPTERS
        media = ADAPTERS[source.adapter].media if source.adapter in ADAPTERS else "manga"
        folder = _unique_folder(db, settings, Series, f"{'novels' if media == 'novel' else 'manga'}/{safe_name(detail.title)}")
        series = Series(title=detail.title, folder_path=folder, alt_titles=[], tags=[], media=media)
        db.add(series)
        db.flush()
    # Fill in what is missing; never overwrite edits.
    series.alt_titles = series.alt_titles or detail.alt_titles
    series.author = series.author or detail.author
    series.summary = series.summary or detail.summary
    series.status = detail.status or series.status
    series.language = series.language or detail.language
    series.tags = series.tags or detail.tags

    link = db.scalar(select(SeriesSource).where(SeriesSource.series_id == series.id,
                                                SeriesSource.source_id == source.id))
    if link is None:
        priority = db.scalar(select(func.count()).select_from(SeriesSource)
                             .where(SeriesSource.series_id == series.id)) or 0
        db.add(SeriesSource(series_id=series.id, source_id=source.id, remote_id=detail.remote_id,
                            priority=priority, last_checked_at=utcnow()))
    db.flush()
    sync_chapters(db, series, source.id, chapters)

    if cover and not series.cover_path:
        target = settings.data_dir / series.folder_path / "cover.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        if save_cover(cover, target):
            series.cover_path = f"{series.folder_path}/cover.jpg"

    if library and db.scalar(select(LibraryEntry.id).where(LibraryEntry.user_id == user.id,
                                                           LibraryEntry.series_id == series.id)) is None:
        db.add(LibraryEntry(user_id=user.id, series_id=series.id))
    db.commit()
    return series


def sync_chapters(db: DbSession, series: Series, source_id: int, chapters: list[ChapterInfo],
                  created: list[Chapter] | None = None) -> int:
    """Add chapters the source has that we don't know yet. Returns how many are new;
    the new Chapter rows are appended to `created` when given."""
    known = set(db.scalars(select(ChapterSource.remote_id).where(ChapterSource.source_id == source_id)).all())
    new = 0
    for info in chapters:
        if info.remote_id in known:
            continue
        chapter = db.scalar(select(Chapter).where(Chapter.series_id == series.id, Chapter.number == info.number,
                                                  Chapter.language == info.language))
        if chapter is None and info.language:
            # A hand-uploaded chapter with no language is the same chapter: adopt it.
            chapter = db.scalar(select(Chapter).where(Chapter.series_id == series.id, Chapter.number == info.number,
                                                      Chapter.language == ""))
            if chapter is not None:
                chapter.language = info.language
        if chapter is None:
            chapter = Chapter(series_id=series.id, number=info.number, language=info.language,
                              title=info.title, page_count=info.page_count)
            db.add(chapter)
            db.flush()
            new += 1
            if created is not None:
                created.append(chapter)
        db.add(ChapterSource(chapter_id=chapter.id, source_id=source_id, remote_id=info.remote_id,
                             group_name=info.group, page_count=info.page_count, published_at=info.published_at))
        known.add(info.remote_id)
    link = db.scalar(select(SeriesSource).where(SeriesSource.series_id == series.id,
                                                SeriesSource.source_id == source_id))
    if link:
        link.last_checked_at = utcnow()
    db.flush()
    return new


def chapter_label(series: Series, chapter: Chapter) -> str:
    return f"{series.title} · Chapter {format_number(chapter.number)}"


def queue_downloads(db: DbSession, user: User, series: Series, chapters: list[Chapter], runner) -> list[Job]:
    """One job per chapter that is not on the server yet and not already queued."""
    active = set(db.scalars(select(Job.params["chapter_id"].as_integer()).where(
        Job.kind == "download", Job.series_id == series.id,
        Job.state.in_(("queued", "running", "paused")))).all())
    jobs = []
    for chapter in chapters:
        if chapter.file_path or chapter.id in active:
            continue
        link = db.scalar(
            select(ChapterSource).join(SeriesSource, (SeriesSource.source_id == ChapterSource.source_id)
                                       & (SeriesSource.series_id == series.id))
            .join(SourceRow, SourceRow.id == ChapterSource.source_id)
            .where(ChapterSource.chapter_id == chapter.id, SourceRow.enabled.is_(True))
            .order_by(SeriesSource.priority)
        )
        if link is None:
            continue  # no enabled source has this chapter
        job = Job(user_id=user.id, kind="download", series_id=series.id, message="Waiting to start",
                  params={"chapter_id": chapter.id, "source_id": link.source_id, "remote_id": link.remote_id,
                          "label": chapter_label(series, chapter)})
        db.add(job)
        jobs.append(job)
    db.commit()
    for job in jobs:
        runner.submit(job.id)
    return jobs


# ---------- the download job ----------


def download_handler(db: DbSession, settings: Settings, job: Job, ctx: JobContext) -> str:
    chapter = db.get(Chapter, job.params.get("chapter_id"))
    series = db.get(Series, job.series_id) if job.series_id else None
    source = db.get(SourceRow, job.params.get("source_id"))
    if chapter is None or series is None:
        raise JobFailed("The chapter or series was deleted.")
    if source is None or not source.enabled:
        raise JobFailed("The source is gone or turned off. Turn it on in Settings, then retry.")
    if chapter.file_path:
        return "Already on the server."
    if series.media == "novel":
        return _download_novel(db, settings, job, ctx, chapter, series, source)

    tmp = settings.data_dir / "tmp" / f"dl-{uuid.uuid4().hex}.cbz.part"
    session_factory = ctx.runner.Session
    try:
        try:
            pages = asyncio.run(_fetch_all(source, job.params["remote_id"], ctx))
        except SourceError as e:
            record_health(session_factory, source.id, False, str(e))
            raise JobFailed(str(e)) from e
        record_health(session_factory, source.id, True)

        ctx.check()
        ctx.progress(97, "Packing CBZ")
        write_cbz(tmp, pages, comicinfo_xml(series.title, chapter.number, chapter.title,
                                            chapter.language or None, series.author, len(pages)))
        final = settings.data_dir / series.folder_path / chapter_filename(chapter.number, chapter.language)
        final.parent.mkdir(parents=True, exist_ok=True)
        db.refresh(chapter)
        chapter.file_path = f"{series.folder_path}/{final.name}"
        chapter.page_count = len(pages)
        chapter.size = tmp.stat().st_size
        chapter.downloaded_at = utcnow()
        if not series.cover_path:
            cover = settings.data_dir / series.folder_path / "cover.jpg"
            if save_cover(pages[0][1], cover):
                series.cover_path = f"{series.folder_path}/cover.jpg"
        db.flush()
        os.replace(tmp, final)  # one step: the library never sees a half-written file
        try:
            db.commit()
        except Exception:
            final.unlink(missing_ok=True)
            raise
        return f"Downloaded {job.params.get('label', 'chapter')} ({len(pages)} pages)."
    finally:
        tmp.unlink(missing_ok=True)


def _download_novel(db: DbSession, settings: Settings, job: Job, ctx: JobContext, chapter: Chapter,
                    series: Series, source: SourceRow) -> str:
    async def fetch() -> str:
        async with new_client() as http:
            adapter = make_adapter(source, http)
            return await _retry(lambda: adapter.chapter_text(job.params["remote_id"]))

    try:
        ctx.progress(5, "Fetching text")
        html = clean_html(asyncio.run(fetch()))
    except SourceError as e:
        record_health(ctx.runner.Session, source.id, False, str(e))
        raise JobFailed(str(e)) from e
    record_health(ctx.runner.Session, source.id, True)
    if not html:
        raise JobFailed("The source sent an empty chapter.")
    ctx.check()
    final = settings.data_dir / series.folder_path / f"c{int(chapter.number * 100):06d}-{uuid.uuid4().hex[:6]}.html"
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = settings.data_dir / "tmp" / f"dl-{uuid.uuid4().hex}.html.part"
    try:
        tmp.write_text(html, encoding="utf-8")
        db.refresh(chapter)
        chapter.file_path = f"{series.folder_path}/{final.name}"
        chapter.size = tmp.stat().st_size
        chapter.downloaded_at = utcnow()
        db.flush()
        os.replace(tmp, final)
        try:
            db.commit()
        except Exception:
            final.unlink(missing_ok=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)
    return f"Downloaded {job.params.get('label', 'chapter')}."


async def _fetch_all(source: SourceRow, remote_id: str, ctx: JobContext) -> list[tuple[str, bytes]]:
    async with new_client() as http:
        adapter = make_adapter(source, http)
        ctx.progress(1, "Finding pages")
        refs = await _retry(lambda: adapter.pages(remote_id))
        total = len(refs)
        results: list[tuple[str, bytes] | None] = [None] * total
        done = 0
        sem = asyncio.Semaphore(PAGE_WORKERS)
        stop: list[BaseException] = []

        async def one(i: int) -> None:
            nonlocal done
            async with sem:
                if stop:
                    return
                try:
                    await asyncio.to_thread(ctx.check)
                except JobStopped as e:
                    stop.append(e)
                    return
                data = await _retry(lambda: adapter.fetch_page(refs[i]))
                ext = sniff_image(data)
                if ext is None:
                    raise SourceError(f"Page {i + 1} is not an image (the source may have changed).")
                results[i] = (ext, data)
                done += 1
                await asyncio.to_thread(ctx.progress, 2 + 94 * done / total, f"Page {done} of {total}")

        await asyncio.gather(*(one(i) for i in range(total)))
        if stop:
            raise stop[0]
        return [r for r in results if r is not None]


async def _retry(make_call):
    delay = 1.0
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return await make_call()
        except SourceError:
            if attempt == ATTEMPTS:
                raise
            await asyncio.sleep(delay)
            delay *= 2
