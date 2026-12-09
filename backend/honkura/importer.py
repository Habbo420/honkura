"""Turn an uploaded file into library content (L6).

CBZ/CBR -> a chapter of a manga series, repacked as a clean CBZ with ComicInfo.xml.
EPUB    -> a book, with title, authors, cover and so on read from the file.
PDF     -> a book (kept as PDF so its text stays selectable and searchable).

Every file is written to data/tmp first and moved into place in one step, so a
half-written file never shows up in the library.
"""

import logging
import os
import shutil
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .files.comics import ComicError, comicinfo_xml, read_comic, write_cbz
from .files.covers import pdf_cover, save_cover
from .files.epub import BookInfo, EpubError, read_epub
from .files.naming import chapter_filename, format_number, guess_chapter, safe_name
from .models import Book, BookFile, Chapter, LibraryEntry, Series, User, utcnow

log = logging.getLogger(__name__)

COMIC_EXTS = {".cbz", ".cbr", ".zip"}
BOOK_EXTS = {".epub", ".pdf"}
SUPPORTED_EXTS = COMIC_EXTS | BOOK_EXTS


@dataclass
class ImportResult:
    filename: str
    status: str  # "imported", "duplicate" or "failed"
    message: str
    kind: str | None = None  # "series" or "book"
    series_id: int | None = None
    chapter_id: int | None = None
    book_id: int | None = None

    def dict(self) -> dict:
        return asdict(self)


class ImportError_(Exception):
    pass


def import_file(
    db: DbSession,
    settings: Settings,
    staged: Path,
    original_name: str,
    user: User,
    series_title: str | None = None,
    series_id: int | None = None,
    meta: BookInfo | None = None,
) -> ImportResult:
    """Import one staged file. The staged file is always removed afterwards.
    `meta` (books only) overrides title and authors and fills in other missing details,
    for example from an online lookup or a person in the Import inbox."""
    ext = Path(original_name).suffix.lower()
    try:
        if ext in COMIC_EXTS:
            return _import_comic(db, settings, staged, original_name, user, series_title, series_id)
        if ext in BOOK_EXTS:
            return _import_book(db, settings, staged, original_name, user, ext.lstrip("."), meta)
        return ImportResult(original_name, "failed",
                            "Unsupported file type. Use EPUB, PDF, CBZ or CBR.")
    except (ComicError, EpubError, ImportError_) as e:
        db.rollback()
        return ImportResult(original_name, "failed", str(e))
    except Exception:
        db.rollback()
        log.exception("import of %s failed", original_name)
        return ImportResult(original_name, "failed", "Something went wrong on the server. See the server log.")
    finally:
        staged.unlink(missing_ok=True)


# ---------- helpers ----------


def _rel(settings: Settings, path: Path) -> str:
    return path.resolve().relative_to(settings.data_dir.resolve()).as_posix()


def _unique_folder(db: DbSession, settings: Settings, model, base: str) -> str:
    """A folder path (relative to data/) that no other series or book uses yet."""
    n = 1
    while True:
        candidate = base if n == 1 else f"{base} ({n})"
        used = db.scalar(select(model.id).where(model.folder_path == candidate))
        if not used and not (settings.data_dir / candidate).exists():
            return candidate
        n += 1


def _temp_path(settings: Settings, suffix: str) -> Path:
    return settings.data_dir / "tmp" / f"{uuid.uuid4().hex}{suffix}.part"


def _ensure_in_library(db: DbSession, user: User, series_id: int | None = None, book_id: int | None = None):
    q = select(LibraryEntry.id).where(LibraryEntry.user_id == user.id)
    q = q.where(LibraryEntry.series_id == series_id) if series_id else q.where(LibraryEntry.book_id == book_id)
    if db.scalar(q) is None:
        db.add(LibraryEntry(user_id=user.id, series_id=series_id, book_id=book_id))


def _place(tmp: Path, final: Path) -> None:
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp, final)  # atomic on the same disk


# ---------- comics ----------


def _import_comic(db, settings, staged, original_name, user, series_title, series_id) -> ImportResult:
    comic = read_comic(staged)
    info = comic.info
    guess = guess_chapter(original_name)

    # Which series?
    series = None
    if series_id is not None:
        series = db.get(Series, series_id)
        if series is None:
            raise ImportError_("The chosen series does not exist.")
    else:
        title = (series_title or info.series or guess.series or Path(original_name).stem).strip()
        series = db.scalar(select(Series).where(func.lower(Series.title) == title.lower()))
        if series is None:
            folder = _unique_folder(db, settings, Series, f"manga/{safe_name(title)}")
            series = Series(title=title, folder_path=folder, alt_titles=[], tags=[])
            db.add(series)
            db.flush()

    # Which chapter?
    language = (info.language or "").strip().lower()
    number = info.number if info.number is not None else guess.number
    if number is None:
        highest = db.scalar(select(func.max(Chapter.number)).where(Chapter.series_id == series.id))
        number = (highest or 0) + 1
    existing = db.scalar(select(Chapter).where(
        Chapter.series_id == series.id, Chapter.number == number, Chapter.language == language))
    if existing is not None and existing.file_path:
        db.rollback()
        return ImportResult(original_name, "duplicate",
                            f"{series.title} chapter {format_number(number)} is already on the server.",
                            kind="series", series_id=series.id, chapter_id=existing.id)

    # Fill in series details the first time we learn them.
    if info.writer and not series.author:
        series.author = info.writer
    if info.summary and not series.summary:
        series.summary = info.summary
    if language and not series.language:
        series.language = language
    if info.tags:
        series.tags = list(dict.fromkeys([*(series.tags or []), *info.tags]))

    title = info.title or guess.title
    tmp = _temp_path(settings, ".cbz")
    final = settings.data_dir / series.folder_path / chapter_filename(number, language)
    try:
        write_cbz(tmp, comic.pages,
                  comicinfo_xml(series.title, number, title, language or None, series.author, len(comic.pages)))
        chapter = existing or Chapter(series_id=series.id, number=number, language=language)
        chapter.title = title
        chapter.page_count = len(comic.pages)
        chapter.size = tmp.stat().st_size
        chapter.downloaded_at = utcnow()
        chapter.file_path = _rel(settings, final.parent) + "/" + final.name
        db.add(chapter)
        db.flush()

        if not series.cover_path:
            cover = settings.data_dir / series.folder_path / "cover.jpg"
            cover.parent.mkdir(parents=True, exist_ok=True)
            if save_cover(comic.pages[0][1], cover):
                series.cover_path = f"{series.folder_path}/cover.jpg"

        _ensure_in_library(db, user, series_id=series.id)
        _place(tmp, final)
        try:
            db.commit()
        except Exception:
            final.unlink(missing_ok=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)

    return ImportResult(original_name, "imported",
                        f"Added {series.title} chapter {format_number(number)} ({len(comic.pages)} pages).",
                        kind="series", series_id=series.id, chapter_id=chapter.id)


# ---------- books ----------


def _title_author_from_name(name: str) -> tuple[str, list[str]]:
    """'Author Name - Book Title.epub' -> ('Book Title', ['Author Name'])."""
    stem = Path(name).stem.replace("_", " ").strip()
    if " - " in stem:
        author, title = stem.split(" - ", 1)
        if author.strip() and title.strip():
            return title.strip(), [author.strip()]
    return stem or "Untitled", []


def _merge(info: BookInfo, meta: BookInfo) -> BookInfo:
    """Title and authors from `meta` win; everything else only fills gaps (the file's own cover first)."""
    return BookInfo(
        title=meta.title or info.title, authors=meta.authors or info.authors,
        language=info.language or meta.language, summary=info.summary or meta.summary,
        publisher=info.publisher or meta.publisher, isbn=info.isbn or meta.isbn,
        tags=info.tags or meta.tags, series_name=info.series_name or meta.series_name,
        series_index=info.series_index if info.series_index is not None else meta.series_index,
        rating=info.rating, cover=info.cover or meta.cover)


def _import_book(db, settings, staged, original_name, user, fmt: str, meta: BookInfo | None = None) -> ImportResult:
    if fmt == "epub":
        info = read_epub(staged)
    else:
        with open(staged, "rb") as f:
            if not f.read(1024).lstrip().startswith(b"%PDF"):
                raise ImportError_("This is not a PDF file.")
        info = BookInfo(cover=pdf_cover(staged))
    if meta is not None:
        info = _merge(info, meta)

    name_title, name_authors = _title_author_from_name(original_name)
    title = info.title or name_title
    authors = info.authors or name_authors

    # Same title and first author = the same book (maybe in another format).
    candidates = db.scalars(select(Book).where(func.lower(Book.title) == title.lower())).all()
    first = (authors[0] if authors else "").casefold()
    book = next((b for b in candidates if ((b.authors or [""])[0]).casefold() == first), None)

    if book is not None:
        has = db.scalar(select(BookFile.id).where(BookFile.book_id == book.id, BookFile.format == fmt))
        if has:
            db.rollback()
            return ImportResult(original_name, "duplicate", f"{title} ({fmt.upper()}) is already on the server.",
                                kind="book", book_id=book.id)
    else:
        author_folder = safe_name(authors[0] if authors else "Unknown Author")
        folder = _unique_folder(db, settings, Book, f"books/{author_folder}/{safe_name(title)}")
        book = Book(
            title=title, authors=authors, language=info.language, summary=info.summary,
            publisher=info.publisher, isbn=info.isbn, tags=info.tags, series_name=info.series_name,
            series_index=info.series_index, rating=info.rating, folder_path=folder,
        )
        db.add(book)
        db.flush()

    final = settings.data_dir / book.folder_path / f"{safe_name(title)}.{fmt}"
    tmp = _temp_path(settings, f".{fmt}")
    try:
        shutil.copyfile(staged, tmp)
        db.add(BookFile(book_id=book.id, format=fmt, file_path=f"{book.folder_path}/{final.name}",
                        size=tmp.stat().st_size))
        if info.cover and not book.cover_path:
            cover = settings.data_dir / book.folder_path / "cover.jpg"
            cover.parent.mkdir(parents=True, exist_ok=True)
            if save_cover(info.cover, cover):
                book.cover_path = f"{book.folder_path}/cover.jpg"
        _ensure_in_library(db, user, book_id=book.id)
        db.flush()
        _place(tmp, final)
        try:
            db.commit()
        except Exception:
            final.unlink(missing_ok=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)

    by = f" by {', '.join(authors)}" if authors else ""
    return ImportResult(original_name, "imported", f"Added {title}{by} ({fmt.upper()}).",
                        kind="book", book_id=book.id)
