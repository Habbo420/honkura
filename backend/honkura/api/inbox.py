"""The Import inbox: downloaded books Honkura could not match confidently (T4)."""

import shutil
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .. import metadata
from ..config import Settings
from ..deps import current_user, get_db, get_settings, require_admin
from ..errors import ApiError, not_found
from ..files.epub import BookInfo
from ..importer import import_file
from ..models import ImportInbox, User
from ..sources.base import _describe

router = APIRouter(tags=["import inbox"])


class CandidateOut(BaseModel):
    key: str
    title: str
    subtitle: str | None = None
    authors: list[str] = []
    year: int | None = None
    cover_id: int | None = None
    isbn: str | None = None
    language: str | None = None
    subjects: list[str] = []
    score: float = 0
    cover_url: str | None = None


class InboxOut(BaseModel):
    id: int
    original_name: str
    format: str
    size: int
    guessed_title: str | None
    guessed_authors: list[str]
    reason: str | None
    candidates: list[CandidateOut]
    created_at: datetime


def _out(item: ImportInbox) -> InboxOut:
    cands = []
    for c in item.candidates or []:
        cand = metadata.Candidate(**c)
        cands.append(CandidateOut(**cand.dict(), cover_url=cand.cover_url))
    return InboxOut(id=item.id, original_name=item.original_name, format=item.format, size=item.size,
                    guessed_title=item.guessed_title, guessed_authors=item.guessed_authors or [],
                    reason=item.reason, candidates=cands, created_at=item.created_at)


def _mine(db: DbSession, user: User, item_id: int) -> ImportInbox:
    item = db.get(ImportInbox, item_id)
    if item is None or item.state != "pending" or (item.user_id != user.id and not user.is_admin):
        raise not_found("inbox item")
    return item


@router.get("/import/inbox", response_model=list[InboxOut])
def list_inbox(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    """Files waiting for a person to say what they are. Admins see everyone's."""
    q = select(ImportInbox).where(ImportInbox.state == "pending").order_by(ImportInbox.id)
    if not user.is_admin:
        q = q.where(ImportInbox.user_id == user.id)
    return [_out(i) for i in db.scalars(q)]


@router.get("/import/inbox/{item_id}/lookup", response_model=list[CandidateOut])
async def lookup(item_id: int, request: Request, q: str = Query(..., min_length=1, max_length=200),
                 author: str | None = Query(None, max_length=200), user: User = Depends(current_user),
                 db: DbSession = Depends(get_db)):
    """Search Open Library by hand for an inbox item."""
    _mine(db, user, item_id)
    try:
        found = await metadata.search(request.app.state.http, q, [author] if author else None, limit=10,
                                      free_text=not author)
    except Exception as e:  # network trouble must not become a crash
        raise ApiError(502, "lookup_failed", f"Open Library did not answer ({_describe(e)}).") from e
    return [CandidateOut(**c.dict(), cover_url=c.cover_url) for c in found]


class ResolveIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=10)
    candidate: CandidateOut | None = None  # an Open Library match to take the rest of the details from


class ResolveOut(BaseModel):
    book_id: int | None
    message: str


@router.post("/import/inbox/{item_id}/resolve", response_model=ResolveOut)
async def resolve(item_id: int, body: ResolveIn, request: Request, user: User = Depends(current_user),
                  db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Import the file with the title and authors a person chose."""
    item = _mine(db, user, item_id)
    path = settings.data_dir / item.path
    if not path.is_file():
        raise ApiError(410, "gone", "The file is no longer there.")
    meta = BookInfo(title=body.title.strip(), authors=[a.strip() for a in body.authors if a.strip()])
    if body.candidate is not None:
        c = metadata.Candidate(**body.candidate.model_dump(exclude={"cover_url"}))
        try:
            full = await metadata.details(request.app.state.http, c)
            meta = BookInfo(title=meta.title, authors=meta.authors or full.authors, summary=full.summary,
                            isbn=full.isbn, language=full.language, tags=full.tags, cover=full.cover)
        except Exception:
            pass  # the person's own title and authors still work
    owner = db.get(User, item.user_id) if item.user_id else user
    staged = settings.data_dir / "tmp" / f"inbox-{item.id}{path.suffix}"
    shutil.copyfile(path, staged)
    res = import_file(db, settings, staged, item.original_name, owner or user, meta=meta)
    if res.status == "failed":
        raise ApiError(422, "import_failed", res.message)
    item.state = "imported"
    item.book_id = res.book_id
    db.commit()
    shutil.rmtree(path.parent, ignore_errors=True)
    return ResolveOut(book_id=res.book_id, message=res.message)


@router.delete("/import/inbox/{item_id}", status_code=204)
def discard(item_id: int, user: User = Depends(current_user), db: DbSession = Depends(get_db),
            settings: Settings = Depends(get_settings)):
    item = _mine(db, user, item_id)
    item.state = "discarded"
    db.commit()
    shutil.rmtree((settings.data_dir / item.path).parent, ignore_errors=True)
