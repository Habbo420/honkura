"""The 'convert' job: make an EPUB from a book's PDF and add it as another format."""

import os
import shutil
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .config import Settings
from .files.covers import pdf_cover, save_cover
from .files.epub import EpubError, read_epub
from .files.naming import safe_name
from .files.pdf2epub import ConvertError, Meta, convert
from .jobs import JobFailed
from .models import Book, BookFile, Job
from .storage import data_path

ENGINE_NAMES = {"calibre": "Calibre", "builtin": "the built-in converter"}


def convert_handler(db: DbSession, settings: Settings, job: Job, progress) -> str:
    book = db.get(Book, job.book_id) if job.book_id else None
    if book is None:
        raise JobFailed("The book was deleted.")
    pdf = db.scalar(select(BookFile).where(BookFile.book_id == book.id, BookFile.format == "pdf"))
    if pdf is None:
        raise JobFailed("This book has no PDF to convert.")
    if db.scalar(select(BookFile.id).where(BookFile.book_id == book.id, BookFile.format == "epub")):
        raise JobFailed("This book already has an EPUB.")

    work = settings.data_dir / "tmp" / f"convert-{uuid.uuid4().hex}"
    work.mkdir(parents=True)
    try:
        out = work / "book.epub"  # Calibre picks the output format from the extension
        if not book.cover_path:  # e.g. uploaded before PDF covers existed
            _cover_from_pdf(settings, book, data_path(settings, pdf.file_path))
        cover = data_path(settings, book.cover_path) if book.cover_path else None
        meta = Meta(title=book.title, authors=book.authors or [], language=book.language, cover=cover)
        try:
            engine = convert(data_path(settings, pdf.file_path), out, meta,
                             engine=job.params.get("engine", "auto"), progress=progress)
            info = read_epub(out)  # make sure the result opens
        except (ConvertError, EpubError) as e:
            raise JobFailed(str(e)) from e

        if not book.cover_path and info.cover and engine != "calibre":
            cover_path = settings.data_dir / book.folder_path / "cover.jpg"
            if save_cover(info.cover, cover_path):
                book.cover_path = f"{book.folder_path}/cover.jpg"

        final = settings.data_dir / book.folder_path / f"{safe_name(book.title)}.epub"
        n = 2
        while final.exists():
            final = final.with_name(f"{safe_name(book.title)} ({n}).epub")
            n += 1
        db.add(BookFile(book_id=book.id, format="epub", file_path=f"{book.folder_path}/{final.name}",
                        size=out.stat().st_size))
        db.flush()
        final.parent.mkdir(parents=True, exist_ok=True)
        os.replace(out, final)
        try:
            db.commit()
        except Exception:
            final.unlink(missing_ok=True)
            raise
        return f"Converted to EPUB with {ENGINE_NAMES[engine]}."
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _cover_from_pdf(settings: Settings, book: Book, pdf_file) -> bool:
    """Use the PDF's first page as the book's cover."""
    data = pdf_cover(pdf_file)
    if not data:
        return False
    target = settings.data_dir / book.folder_path / "cover.jpg"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not save_cover(data, target):
        return False
    book.cover_path = f"{book.folder_path}/cover.jpg"
    return True
