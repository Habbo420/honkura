"""Book page, metadata edit, cover and the book file itself (L4, L7)."""

import shutil

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import catalog
from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_admin
from ..errors import not_found
from ..files.naming import safe_name
from ..models import Book, BookFile, LibraryEntry, User
from ..schemas import BookFileOut, BookOut, BookUpdateIn
from ..storage import data_path

router = APIRouter(prefix="/books", tags=["books"])

FILE_TYPES = {"epub": "application/epub+zip", "pdf": "application/pdf", "cbz": "application/vnd.comicbook+zip"}


def _book_or_404(db: DbSession, book_id: int) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise not_found("book")
    return book


def book_out(db: DbSession, book: Book, user: User) -> BookOut:
    files = db.scalars(select(BookFile).where(BookFile.book_id == book.id).order_by(BookFile.format)).all()
    in_library = db.scalar(select(LibraryEntry.id).where(
        LibraryEntry.user_id == user.id, LibraryEntry.book_id == book.id)) is not None
    return BookOut(
        id=book.id, title=book.title, authors=book.authors or [], series_name=book.series_name,
        series_index=book.series_index, summary=book.summary, publisher=book.publisher, language=book.language,
        isbn=book.isbn, rating=book.rating, tags=book.tags or [], cover_url=catalog.cover_url("book", book),
        files=[BookFileOut(format=f.format, size=f.size, url=f"/api/v1/books/{book.id}/file/{f.format}")
               for f in files],
        in_library=in_library, created_at=book.created_at, updated_at=book.updated_at,
    )


@router.get("/{book_id}", response_model=BookOut)
def get_book(book_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    return book_out(db, _book_or_404(db, book_id), user)


@router.patch("/{book_id}", response_model=BookOut)
def update_book(book_id: int, body: BookUpdateIn, admin: User = Depends(require_admin),
                db: DbSession = Depends(get_db)):
    """Edit metadata (admin, because books are shared by everyone). Files on disk are not renamed."""
    book = _book_or_404(db, book_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "title" and not value:
            continue
        setattr(book, field, value)
    db.commit()
    return book_out(db, book, admin)


@router.delete("/{book_id}", status_code=204)
def delete_book(book_id: int, _admin: User = Depends(require_admin), db: DbSession = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    """Delete a book and its files from the server, for everyone (admin)."""
    book = _book_or_404(db, book_id)
    folder = data_path(settings, book.folder_path)
    db.delete(book)
    db.commit()
    if folder != settings.data_dir.resolve() and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
        try:
            folder.parent.rmdir()  # the author folder, if now empty
        except OSError:
            pass


@router.get("/{book_id}/cover")
def book_cover(book_id: int, _user: User = Depends(current_user), db: DbSession = Depends(get_db),
               settings: Settings = Depends(get_settings)):
    book = _book_or_404(db, book_id)
    if not book.cover_path:
        raise not_found("cover")
    return FileResponse(data_path(settings, book.cover_path), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=604800"})


@router.get("/{book_id}/file/{fmt}")
def book_file(book_id: int, fmt: str, _user: User = Depends(current_user), db: DbSession = Depends(get_db),
              settings: Settings = Depends(get_settings)):
    """The book file. Supports range requests, so readers can load parts of large files."""
    book = _book_or_404(db, book_id)
    f = db.scalar(select(BookFile).where(BookFile.book_id == book.id, BookFile.format == fmt.lower()))
    if f is None:
        raise not_found("file")
    return FileResponse(
        data_path(settings, f.file_path),
        media_type=FILE_TYPES.get(f.format, "application/octet-stream"),
        filename=f"{safe_name(book.title)}.{f.format}",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=604800"},
    )
