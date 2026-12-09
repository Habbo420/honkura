"""OPDS 1.2 catalogue: lets reader apps (KOReader, Moon+ Reader, Librera, Foliate...) browse and download
your books. Apps sign in with the same user name and password (HTTP Basic), so use it over your private
network or Tailscale only. Books only; manga stays in the web app."""

import base64
import time
from datetime import datetime, timezone
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session as DbSession

from .. import security
from ..config import Settings
from ..deps import get_db, get_settings, request_token
from ..errors import ApiError
from ..models import Book, BookFile, User
from . import auth as auth_api
from . import books as books_api

router = APIRouter(prefix="/opds", tags=["opds"])

PAGE = 50
NAV = "application/atom+xml;profile=opds-catalog;kind=navigation"
ACQ = "application/atom+xml;profile=opds-catalog;kind=acquisition"
MIME = {**books_api.FILE_TYPES}


def opds_user(request: Request, db: DbSession = Depends(get_db), settings: Settings = Depends(get_settings)) -> User:
    """HTTP Basic (reader apps), or the normal login (a browser that is already signed in)."""
    header = request.headers.get("authorization", "")
    challenge = {"WWW-Authenticate": 'Basic realm="Honkura", charset="UTF-8"'}
    if header.lower().startswith("basic "):
        try:
            name, _, password = base64.b64decode(header[6:]).decode().partition(":")
        except ValueError:
            raise ApiError(401, "bad_credentials", "Bad login.", headers=challenge) from None
        key = (auth_api._client(request), name.lower())
        if len(auth_api._recent_failures(key)) >= auth_api._FAIL_LIMIT:
            raise ApiError(429, "too_many_attempts", "Too many wrong passwords. Try again in 15 minutes.")
        user = db.scalar(select(User).where(User.username == name.lower()))
        if user is None or user.disabled or not security.verify_password(user.password_hash, password):
            auth_api._failures[key].append(time.monotonic())
            raise ApiError(401, "bad_credentials", "Wrong username or password.", headers=challenge)
        auth_api._failures.pop(key, None)
        return user
    token = request_token(request)
    found = security.lookup_session(db, token, settings.session_days) if token else None
    if found is None:
        raise ApiError(401, "not_logged_in", "Please log in.", headers=challenge)
    return found[1]


def _ts(d: datetime | None) -> str:
    return (d or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _feed(request: Request, title: str, self_href: str, kind: str, entries: list[str], extra_links: str = "") -> Response:
    base = "/opds"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/terms/" '
        'xmlns:opds="http://opds-spec.org/2010/catalog" xmlns:os="http://a9.com/-/spec/opensearch/1.1/">\n'
        f"<id>urn:honkura:{escape(self_href)}</id><title>{escape(title)}</title><updated>{_ts(None)}</updated>\n"
        "<author><name>Honkura</name></author>\n"
        f'<link rel="self" href={quoteattr(self_href)} type="{kind}"/>\n'
        f'<link rel="start" href="{base}" type="{NAV}"/>\n'
        f'<link rel="search" href="{base}/search.xml" type="application/opensearchdescription+xml"/>\n'
        f"{extra_links}{''.join(entries)}</feed>\n")
    return Response(xml, media_type=kind)


def _nav(title: str, href: str, note: str, kind: str = ACQ) -> str:
    return (f"<entry><id>urn:honkura:{escape(href)}</id><title>{escape(title)}</title><updated>{_ts(None)}</updated>"
            f'<content type="text">{escape(note)}</content><link rel="subsection" href={quoteattr(href)} type="{kind}"/></entry>\n')


def _entry(book: Book, formats: list[str]) -> str:
    authors = "".join(f"<author><name>{escape(a)}</name></author>" for a in book.authors or [])
    cats = "".join(f"<category term={quoteattr(t)} label={quoteattr(t)}/>" for t in book.tags or [])
    summary = f'<summary type="text">{escape(book.summary)}</summary>' if book.summary else ""
    lang = f"<dc:language>{escape(book.language)}</dc:language>" if book.language else ""
    cover = ""
    if book.cover_path:
        href = f"/opds/books/{book.id}/cover"
        cover = (f'<link rel="http://opds-spec.org/image" href="{href}" type="image/jpeg"/>'
                 f'<link rel="http://opds-spec.org/image/thumbnail" href="{href}" type="image/jpeg"/>')
    links = "".join(f'<link rel="http://opds-spec.org/acquisition" href="/opds/books/{book.id}/file/{f}" '
                    f'type="{MIME.get(f, "application/octet-stream")}"/>' for f in formats)
    return (f"<entry><id>urn:honkura:book:{book.id}</id><title>{escape(book.title)}</title><updated>{_ts(book.updated_at)}</updated>"
            f"{authors}{lang}{summary}{cats}{cover}{links}</entry>\n")


def _books_feed(request: Request, db: DbSession, title: str, href: str, where, order, page: int) -> Response:
    base_q = select(Book).where(where) if where is not None else select(Book)
    books = db.scalars(base_q.order_by(*order).limit(PAGE + 1).offset((page - 1) * PAGE)).all()
    more = len(books) > PAGE
    books = books[:PAGE]
    fmts: dict[int, list[str]] = {}
    if books:
        for bid, fmt in db.execute(select(BookFile.book_id, BookFile.format).where(BookFile.book_id.in_([b.id for b in books]))
                                   .order_by(BookFile.format)):
            fmts.setdefault(bid, []).append(fmt)
    sep = "&" if "?" in href else "?"
    links = f'<link rel="next" href={quoteattr(f"{href}{sep}page={page + 1}")} type="{ACQ}"/>\n' if more else ""
    return _feed(request, title, href if page == 1 else f"{href}{sep}page={page}", ACQ,
                 [_entry(b, fmts.get(b.id, [])) for b in books if fmts.get(b.id)], links)


@router.get("")
def root(request: Request, _user: User = Depends(opds_user)):
    return _feed(request, "Honkura", "/opds", NAV, [
        _nav("Newest books", "/opds/new", "Recently added"),
        _nav("All books", "/opds/books", "A to Z"),
        _nav("Authors", "/opds/authors", "Browse by author", NAV),
    ])


@router.get("/search.xml")
def opensearch(_user: User = Depends(opds_user)):
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
           "<ShortName>Honkura</ShortName><Description>Search your books</Description>"
           f'<Url type="{ACQ}" template="/opds/books?q={{searchTerms}}"/></OpenSearchDescription>')
    return Response(xml, media_type="application/opensearchdescription+xml")


@router.get("/new")
def newest(request: Request, page: int = Query(1, ge=1), _user: User = Depends(opds_user), db: DbSession = Depends(get_db)):
    return _books_feed(request, db, "Newest books", "/opds/new", None, (Book.created_at.desc(), Book.id.desc()), page)


@router.get("/books")
def all_books(request: Request, q: str | None = Query(None, max_length=200), page: int = Query(1, ge=1),
              _user: User = Depends(opds_user), db: DbSession = Depends(get_db)):
    where = None
    href = "/opds/books"
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        where = or_(func.lower(Book.title).like(like), func.lower(cast(Book.authors, String)).like(like))
        href = f"/opds/books?q={quote(q.strip())}"
    return _books_feed(request, db, "Search results" if q else "All books", href, where, (func.lower(Book.title), Book.id), page)


@router.get("/authors")
def authors(request: Request, _user: User = Depends(opds_user), db: DbSession = Depends(get_db)):
    counts: dict[str, int] = {}
    for (names,) in db.execute(select(Book.authors)):
        for a in names or ["Unknown author"]:
            counts[a] = counts.get(a, 0) + 1
    entries = [_nav(a, f"/opds/authors/{quote(a, safe='')}", f"{n} book{'s' if n != 1 else ''}")
               for a, n in sorted(counts.items(), key=lambda kv: kv[0].lower())]
    return _feed(request, "Authors", "/opds/authors", NAV, entries)


@router.get("/authors/{name}")
def by_author(name: str, request: Request, page: int = Query(1, ge=1), _user: User = Depends(opds_user),
              db: DbSession = Depends(get_db)):
    # Authors live in a JSON list, so filter in Python (a household library is small).
    ids = [b.id for b in db.scalars(select(Book)) if name in (b.authors or []) or (name == "Unknown author" and not b.authors)]
    return _books_feed(request, db, name, f"/opds/authors/{quote(name, safe='')}", Book.id.in_(ids),
                       (func.lower(Book.title), Book.id), page)


@router.get("/books/{book_id}/cover")
def cover(book_id: int, user: User = Depends(opds_user), db: DbSession = Depends(get_db),
          settings: Settings = Depends(get_settings)):
    return books_api.book_cover(book_id, user, db, settings)


@router.get("/books/{book_id}/file/{fmt}")
def file(book_id: int, fmt: str, user: User = Depends(opds_user), db: DbSession = Depends(get_db),
         settings: Settings = Depends(get_settings)):
    return books_api.book_file(book_id, fmt, user, db, settings)
