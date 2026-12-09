"""Virtual folders per user, nested to any depth (L9, L10).

Folders live only in the database, so files on disk never move. One item can sit in
several folders. Deleting a folder deletes its subfolders but never the items."""

from fastapi import APIRouter, Depends
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session as DbSession

from ..deps import current_user, get_db
from ..errors import ApiError, not_found
from ..models import Book, Folder, FolderItem, Series, User
from ..schemas import FolderCreateIn, FolderItemsIn, FolderOut, FolderUpdateIn

router = APIRouter(prefix="/folders", tags=["folders"])

MAX_FOLDERS = 10_000


def _own_folder(db: DbSession, user: User, folder_id: int) -> Folder:
    folder = db.get(Folder, folder_id)
    if folder is None or folder.user_id != user.id:
        raise not_found("folder")
    return folder


def _out(db: DbSession, folders: list[Folder]) -> list[FolderOut]:
    counts = dict(db.execute(
        select(FolderItem.folder_id, func.count())
        .where(FolderItem.folder_id.in_([f.id for f in folders])).group_by(FolderItem.folder_id)
    ).all())
    return [FolderOut(id=f.id, parent_id=f.parent_id, name=f.name, position=f.position,
                      item_count=counts.get(f.id, 0)) for f in folders]


@router.get("", response_model=list[FolderOut])
def list_folders(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """All your folders as a flat list; build the tree from parent_id."""
    folders = db.scalars(select(Folder).where(Folder.user_id == user.id)
                         .order_by(Folder.parent_id, Folder.position, Folder.name)).all()
    return _out(db, list(folders))


@router.post("", response_model=FolderOut, status_code=201)
def create_folder(body: FolderCreateIn, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    if body.parent_id is not None:
        _own_folder(db, user, body.parent_id)
    if (db.scalar(select(func.count()).select_from(Folder).where(Folder.user_id == user.id)) or 0) >= MAX_FOLDERS:
        raise ApiError(409, "too_many_folders", "You have reached the folder limit.")
    last = db.scalar(select(func.max(Folder.position)).where(
        Folder.user_id == user.id, Folder.parent_id.is_(body.parent_id) if body.parent_id is None
        else Folder.parent_id == body.parent_id))
    folder = Folder(user_id=user.id, parent_id=body.parent_id, name=body.name.strip(),
                    position=(last if last is not None else -1) + 1)
    db.add(folder)
    db.commit()
    return _out(db, [folder])[0]


@router.patch("/{folder_id}", response_model=FolderOut)
def update_folder(folder_id: int, body: FolderUpdateIn, user: User = Depends(current_user),
                  db: DbSession = Depends(get_db)):
    """Rename, move under another folder (parent_id, null = top level) or reorder (position)."""
    folder = _own_folder(db, user, folder_id)
    sent = body.model_fields_set
    if "name" in sent and body.name:
        folder.name = body.name.strip()
    if "parent_id" in sent:
        if body.parent_id is not None:
            # Refuse to move a folder inside itself or one of its own subfolders.
            cursor = _own_folder(db, user, body.parent_id)
            while cursor is not None:
                if cursor.id == folder.id:
                    raise ApiError(409, "folder_cycle", "A folder can't go inside itself.")
                cursor = db.get(Folder, cursor.parent_id) if cursor.parent_id else None
        folder.parent_id = body.parent_id
    if "position" in sent and body.position is not None:
        folder.position = body.position
    db.commit()
    return _out(db, [folder])[0]


@router.delete("/{folder_id}", status_code=204)
def delete_folder(folder_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    db.delete(_own_folder(db, user, folder_id))
    db.commit()


@router.put("/{folder_id}/items", response_model=FolderOut)
def change_folder_items(folder_id: int, body: FolderItemsIn, user: User = Depends(current_user),
                        db: DbSession = Depends(get_db)):
    """Add and/or remove series and books. Adding something already there is fine."""
    folder = _own_folder(db, user, folder_id)
    series_ids = {r.series_id for r in body.add if r.series_id is not None}
    book_ids = {r.book_id for r in body.add if r.book_id is not None}
    found_s = set(db.scalars(select(Series.id).where(Series.id.in_(series_ids))).all())
    found_b = set(db.scalars(select(Book.id).where(Book.id.in_(book_ids))).all())
    if found_s != series_ids or found_b != book_ids:
        raise not_found("series or book")

    rows = [{"folder_id": folder.id, "series_id": s, "book_id": None} for s in series_ids]
    rows += [{"folder_id": folder.id, "series_id": None, "book_id": b} for b in book_ids]
    for row in rows:  # partial unique indexes need one statement per kind of conflict target
        db.execute(insert(FolderItem).values(**row).on_conflict_do_nothing())

    rm_s = [r.series_id for r in body.remove if r.series_id is not None]
    rm_b = [r.book_id for r in body.remove if r.book_id is not None]
    if rm_s:
        db.execute(delete(FolderItem).where(FolderItem.folder_id == folder.id, FolderItem.series_id.in_(rm_s)))
    if rm_b:
        db.execute(delete(FolderItem).where(FolderItem.folder_id == folder.id, FolderItem.book_id.in_(rm_b)))
    db.commit()
    return _out(db, [folder])[0]
