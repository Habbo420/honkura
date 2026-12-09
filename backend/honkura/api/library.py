"""The user's library grid, search, filters and browse-panel counts (L1, L2, L8, L11)."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from .. import catalog
from ..deps import Paging, current_user, get_db, paging
from ..errors import not_found
from ..models import Book, Folder, FolderItem, LibraryEntry, Series, User
from ..schemas import Facets, ItemRef, LibraryItem, Page

router = APIRouter(prefix="/library", tags=["library"])

Scope = Literal["library", "all"]
KindQ = Literal["series", "book"]
Sort = Literal["title", "recently_read", "recently_added", "author"]


@router.get("", response_model=Page[LibraryItem])
def list_library(
    scope: Scope = "library",
    kind: KindQ | None = None,
    q: str | None = Query(None, max_length=200, description="search title, author, tags"),
    author: str | None = None,
    tag: str | None = None,
    series: str | None = Query(None, description="book series name"),
    format: str | None = None,
    language: str | None = None,
    publisher: str | None = None,
    rating: int | None = None,
    unread: bool | None = None,
    folder_id: int | None = None,
    sort: Sort = "title",
    order: Literal["asc", "desc"] | None = None,
    p: Paging = Depends(paging),
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    members = None
    if folder_id is not None:
        folder = db.get(Folder, folder_id)
        if folder is None or folder.user_id != user.id:
            raise not_found("folder")
        members = catalog.folder_members(db, folder_id)
    items = catalog.load_items(db, user.id, scope, kind)
    items = catalog.filter_items(items, q=q, author=author, tag=tag, series=series, fmt=format,
                                 language=language, publisher=publisher, rating=rating,
                                 unread=unread, members=members)
    items = catalog.sort_items(items, sort, order)
    page = items[p.offset:p.offset + p.page_size]
    return Page(items=[LibraryItem(**it) for it in page], page=p.page, page_size=p.page_size, total=len(items))


@router.get("/facets", response_model=Facets)
def library_facets(
    scope: Scope = "library",
    kind: KindQ | None = None,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    """Counts for the browse panel: authors, series, tags, formats, languages, publishers, ratings."""
    return catalog.facets(catalog.load_items(db, user.id, scope, kind))


class TitleEntry(BaseModel):
    kind: Literal["series", "book"]
    id: int
    title: str


@router.get("/titles", response_model=list[TitleEntry])
def library_titles(
    scope: Scope = "library",
    kind: KindQ | None = None,
    user: User = Depends(current_user),
    db: DbSession = Depends(get_db),
):
    """Every title A-Z, for the Titles list in the browse panel."""
    items = catalog.sort_items(catalog.load_items(db, user.id, scope, kind), "title", None)
    return [TitleEntry(kind=it["kind"], id=it["id"], title=it["title"]) for it in items]


@router.post("", status_code=201)
def add_to_library(ref: ItemRef, response: Response, user: User = Depends(current_user),
                   db: DbSession = Depends(get_db)):
    if ref.series_id is not None and db.get(Series, ref.series_id) is None:
        raise not_found("series")
    if ref.book_id is not None and db.get(Book, ref.book_id) is None:
        raise not_found("book")
    q = select(LibraryEntry).where(LibraryEntry.user_id == user.id)
    q = q.where(LibraryEntry.series_id == ref.series_id) if ref.series_id else q.where(LibraryEntry.book_id == ref.book_id)
    if db.scalar(q) is not None:
        response.status_code = 200
        return {"added": False}
    db.add(LibraryEntry(user_id=user.id, series_id=ref.series_id, book_id=ref.book_id))
    db.commit()
    return {"added": True}


def _remove(db: DbSession, user: User, series_id: int | None = None, book_id: int | None = None) -> None:
    col_e = LibraryEntry.series_id if series_id else LibraryEntry.book_id
    col_f = FolderItem.series_id if series_id else FolderItem.book_id
    item_id = series_id or book_id
    result = db.execute(delete(LibraryEntry).where(LibraryEntry.user_id == user.id, col_e == item_id))
    if result.rowcount == 0:
        raise not_found("library item")
    # Also take it out of this user's folders. Reading progress is kept.
    user_folders = select(Folder.id).where(Folder.user_id == user.id)
    db.execute(delete(FolderItem).where(FolderItem.folder_id.in_(user_folders), col_f == item_id))
    db.commit()


@router.delete("/series/{series_id}", status_code=204)
def remove_series(series_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Removes the series from your library only. The files stay on the server."""
    _remove(db, user, series_id=series_id)


@router.delete("/books/{book_id}", status_code=204)
def remove_book(book_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Removes the book from your library only. The files stay on the server."""
    _remove(db, user, book_id=book_id)
