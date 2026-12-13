"""Shapes of API requests and responses."""

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

T = TypeVar("T")

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,32}$"


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int


def _norm_username(v: str) -> str:
    return v.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Literal["admin", "user"]
    can_download: bool
    can_add_sources: bool
    can_torrent: bool
    show_manga: bool
    show_books: bool
    disabled: bool
    created_at: datetime


class PrefsIn(BaseModel):
    show_manga: bool | None = None
    show_books: bool | None = None


class SetupStatus(BaseModel):
    needs_setup: bool  # true until the first (admin) account exists


class RegisterIn(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=256)

    _norm = field_validator("username")(_norm_username)


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    device: str | None = Field(None, max_length=64)
    # Ask for the token in the reply (for non-browser clients). Browsers use the cookie.
    want_token: bool = False

    _norm = field_validator("username")(_norm_username)


class LoginOut(BaseModel):
    user: UserOut
    token: str | None = None


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class UserCreateIn(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=256)
    role: Literal["admin", "user"] = "user"
    can_download: bool = True
    can_add_sources: bool = False
    can_torrent: bool = False

    _norm = field_validator("username")(_norm_username)


class UserUpdateIn(BaseModel):
    role: Literal["admin", "user"] | None = None
    can_download: bool | None = None
    can_add_sources: bool | None = None
    can_torrent: bool | None = None
    disabled: bool | None = None
    # Admin sets a new password for the user (for a forgotten password).
    password: str | None = Field(None, min_length=8, max_length=256)


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    data_dir_writable: bool


# ---------- library items ----------

Kind = Literal["series", "book"]


class ItemRef(BaseModel):
    """Points at exactly one series or one book."""

    series_id: int | None = None
    book_id: int | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.series_id is None) == (self.book_id is None):
            raise ValueError("give exactly one of series_id or book_id")
        return self


class LibraryItem(BaseModel):
    kind: Kind
    id: int
    title: str
    authors: list[str]
    cover_url: str | None
    tags: list[str]
    language: str | None
    status: str | None = None
    series_name: str | None = None
    series_index: float | None = None
    publisher: str | None = None
    rating: int | None = None
    formats: list[str]
    chapter_count: int = 0
    media: str | None = None  # "manga" or "novel" for series
    unread_count: int = 0
    progress_percent: float | None = None
    in_library: bool
    added_at: datetime
    last_read_at: datetime | None = None


class FacetValue(BaseModel):
    value: str
    count: int


class Facets(BaseModel):
    authors: list[FacetValue]
    series: list[FacetValue]
    tags: list[FacetValue]
    formats: list[FacetValue]
    languages: list[FacetValue]
    publishers: list[FacetValue]
    ratings: list[FacetValue]


class ChapterOut(BaseModel):
    id: int
    series_id: int
    number: float
    title: str | None
    language: str
    page_count: int | None
    size: int | None
    downloaded: bool
    downloaded_at: datetime | None
    read: bool
    last_page: int | None = None  # where this user stopped in this chapter
    downloadable: bool = False  # a source has it
    download_state: str | None = None  # queued, running, paused or failed (latest download job)
    group: str | None = None  # who translated it


class ChapterDetail(ChapterOut):
    series_title: str
    media: str = "manga"
    prev_id: int | None
    next_id: int | None


class SeriesOut(BaseModel):
    id: int
    title: str
    alt_titles: list[str]
    author: str | None
    summary: str | None
    status: str | None
    language: str | None
    tags: list[str]
    cover_url: str | None
    media: str = "manga"
    chapter_count: int
    unread_count: int
    in_library: bool
    follow_new_chapters: bool
    sources: list[dict] = []  # [{source_id, name, remote_id}]
    created_at: datetime
    updated_at: datetime


class SeriesUpdateIn(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=500)
    alt_titles: list[str] | None = None
    author: str | None = Field(None, max_length=500)
    summary: str | None = None
    status: str | None = Field(None, max_length=32)
    language: str | None = Field(None, max_length=16)
    tags: list[str] | None = None


class BookFileOut(BaseModel):
    format: str
    size: int
    url: str


class BookOut(BaseModel):
    id: int
    title: str
    authors: list[str]
    series_name: str | None
    series_index: float | None
    summary: str | None
    publisher: str | None
    language: str | None
    isbn: str | None
    rating: int | None
    tags: list[str]
    cover_url: str | None
    files: list[BookFileOut]
    in_library: bool
    created_at: datetime
    updated_at: datetime


class BookUpdateIn(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=500)
    authors: list[str] | None = None
    series_name: str | None = Field(None, max_length=500)
    series_index: float | None = None
    summary: str | None = None
    publisher: str | None = Field(None, max_length=500)
    language: str | None = Field(None, max_length=16)
    isbn: str | None = Field(None, max_length=32)
    rating: int | None = Field(None, ge=0, le=10)
    tags: list[str] | None = None


class ReadMarkIn(BaseModel):
    chapter_ids: list[int] = Field(min_length=1, max_length=5000)
    read: bool = True


class PageList(BaseModel):
    chapter_id: int
    count: int
    urls: list[str]


# ---------- progress ----------


class ProgressIn(BaseModel):
    device: str = Field("", max_length=64)
    chapter_id: int | None = None  # manga
    page: int | None = Field(None, ge=1)  # manga, 1-based
    cfi: str | None = Field(None, max_length=1000)  # EPUB position
    percent: float | None = Field(None, ge=0, le=100)
    # When the reader moved there. Older than what the server has = ignored (last write wins).
    updated_at: datetime | None = None


class ProgressOut(BaseModel):
    device: str
    chapter_id: int | None
    page: int | None
    cfi: str | None
    percent: float | None
    updated_at: datetime


class ProgressState(BaseModel):
    latest: ProgressOut | None  # where to resume
    devices: list[ProgressOut]


# ---------- folders ----------


class FolderOut(BaseModel):
    id: int
    parent_id: int | None
    name: str
    position: int
    item_count: int


class FolderCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: int | None = None


class FolderUpdateIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    parent_id: int | None = None  # send null to move to the top level
    position: int | None = None


class FolderItemsIn(BaseModel):
    add: list[ItemRef] = Field(default_factory=list, max_length=5000)
    remove: list[ItemRef] = Field(default_factory=list, max_length=5000)


# ---------- uploads ----------


class UploadResult(BaseModel):
    filename: str
    status: Literal["imported", "duplicate", "failed"]
    message: str
    kind: Kind | None = None
    series_id: int | None = None
    chapter_id: int | None = None
    book_id: int | None = None


class UploadOut(BaseModel):
    results: list[UploadResult]
