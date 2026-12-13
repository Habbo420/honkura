"""Database tables for phase 1.

Files are stored once and shared. Users own only their relationship to a title
(library entry, folders, progress, read marks), never a copy of the file.
Tables for sources, downloads and imports arrive with the phases that need them.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Stores UTC; always hands back timezone-aware datetimes (SQLite drops the zone)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    pass


# One item reference = exactly one of series_id / book_id.
ONE_ITEM = "(series_id IS NULL) <> (book_id IS NULL)"


# ---------- accounts ----------


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="user")  # "admin" or "user"
    can_download: Mapped[bool] = mapped_column(Boolean, default=True)
    can_add_sources: Mapped[bool] = mapped_column(Boolean, default=False)
    can_torrent: Mapped[bool] = mapped_column(Boolean, default=False)
    show_manga: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # own choice: manga/comics in my library
    show_books: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # own choice: books in my library
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (CheckConstraint("role IN ('admin', 'user')", name="ck_user_role"),)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class Session(Base):
    __tablename__ = "session"

    # SHA-256 of the login token. The token itself is never stored.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    device: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


# ---------- shared catalogue ----------


class Series(Base):
    __tablename__ = "series"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(500), index=True)
    alt_titles: Mapped[list] = mapped_column(JSON, default=list)
    author: Mapped[str | None] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(32))  # ongoing, completed, ...
    language: Mapped[str | None] = mapped_column(String(16))
    tags: Mapped[list] = mapped_column(JSON, default=list)
    cover_path: Mapped[str | None] = mapped_column(String(1000))
    folder_path: Mapped[str] = mapped_column(String(1000))  # relative to data/
    media: Mapped[str] = mapped_column(String(16), default="manga", server_default="manga")  # manga | novel
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Chapter(Base):
    __tablename__ = "chapter"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)
    number: Mapped[float] = mapped_column(Float)
    title: Mapped[str | None] = mapped_column(String(500))
    language: Mapped[str] = mapped_column(String(16), default="")
    file_path: Mapped[str | None] = mapped_column(String(1000))  # relative to data/
    size: Mapped[int | None] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    downloaded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    # Chapter identity: series + number + language, so duplicates are detected.
    __table_args__ = (UniqueConstraint("series_id", "number", "language", name="uq_chapter_identity"),)


class Book(Base):
    __tablename__ = "book"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(500), index=True)
    authors: Mapped[list] = mapped_column(JSON, default=list)
    series_name: Mapped[str | None] = mapped_column(String(500))
    series_index: Mapped[float | None] = mapped_column(Float)
    summary: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(String(500))
    language: Mapped[str | None] = mapped_column(String(16))
    isbn: Mapped[str | None] = mapped_column(String(32))
    rating: Mapped[int | None] = mapped_column(Integer)  # 0-10
    tags: Mapped[list] = mapped_column(JSON, default=list)
    cover_path: Mapped[str | None] = mapped_column(String(1000))
    folder_path: Mapped[str] = mapped_column(String(1000))  # relative to data/
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class BookFile(Base):
    __tablename__ = "book_file"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"), index=True)
    format: Mapped[str] = mapped_column(String(16))  # epub, pdf, cbz ...
    file_path: Mapped[str] = mapped_column(String(1000))  # relative to data/
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("book_id", "format", name="uq_book_file_format"),)


# ---------- per-user ----------


class LibraryEntry(Base):
    __tablename__ = "library_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"))
    follow_new_chapters: Mapped[bool] = mapped_column(Boolean, default=False)
    added_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        CheckConstraint(ONE_ITEM, name="ck_library_entry_one_item"),
        Index("uq_library_series", "user_id", "series_id", unique=True,
              sqlite_where=text("series_id IS NOT NULL")),
        Index("uq_library_book", "user_id", "book_id", unique=True,
              sqlite_where=text("book_id IS NOT NULL")),
    )


class Folder(Base):
    """Virtual folder: lives only in the database, files on disk never move."""

    __tablename__ = "folder"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("folder.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class FolderItem(Base):
    __tablename__ = "folder_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_id: Mapped[int] = mapped_column(ForeignKey("folder.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    added_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        CheckConstraint(ONE_ITEM, name="ck_folder_item_one_item"),
        Index("uq_folder_series", "folder_id", "series_id", unique=True,
              sqlite_where=text("series_id IS NOT NULL")),
        Index("uq_folder_book", "folder_id", "book_id", unique=True,
              sqlite_where=text("book_id IS NOT NULL")),
    )


class ChapterRead(Base):
    """A user has finished a chapter. Drives unread badges and read marks."""

    __tablename__ = "chapter_read"

    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id", ondelete="CASCADE"), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Progress(Base):
    """Reading position, one row per user, item and device. Resume uses the newest row."""

    __tablename__ = "progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"))
    device: Mapped[str] = mapped_column(String(64), default="")
    chapter_id: Mapped[int | None] = mapped_column(ForeignKey("chapter.id", ondelete="SET NULL"))
    page: Mapped[int | None] = mapped_column(Integer)
    cfi: Mapped[str | None] = mapped_column(String(1000))  # EPUB position
    percent: Mapped[float | None] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        CheckConstraint(ONE_ITEM, name="ck_progress_one_item"),
        Index("uq_progress_series", "user_id", "series_id", "device", unique=True,
              sqlite_where=text("series_id IS NOT NULL")),
        Index("uq_progress_book", "user_id", "book_id", "device", unique=True,
              sqlite_where=text("book_id IS NOT NULL")),
    )


# ---------- background work ----------


class Job(Base):
    """Background work: PDF conversion now, downloads and imports in later phases.
    Survives restarts: a job that was running when the server stopped is queued again."""

    __tablename__ = "job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("user.id", ondelete="SET NULL"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # "convert", later "download", "import"
    state: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[float] = mapped_column(Float, default=0)  # 0-100
    message: Mapped[str | None] = mapped_column(String(1000))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("state IN ('queued', 'running', 'paused', 'done', 'failed', 'cancelled')", name="ck_job_state"),
    )


# ---------- sources (phase 2) ----------


class Source(Base):
    """An installed manga source, reached through an adapter (MangaDex, later Suwayomi and plugins)."""

    __tablename__ = "source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    adapter: Mapped[str] = mapped_column(String(64))  # which adapter class, e.g. "mangadex"
    name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    health: Mapped[str] = mapped_column(String(16), default="ok")  # ok, degraded, down
    fail_count: Mapped[int] = mapped_column(Integer, default=0)  # failures in a row
    last_error: Mapped[str | None] = mapped_column(String(1000))
    last_ok_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SeriesSource(Base):
    """Where a series can be fetched from. A series can have several (fallbacks)."""

    __tablename__ = "series_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id", ondelete="CASCADE"))
    remote_id: Mapped[str] = mapped_column(String(500))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(String(1000))  # last failed new-chapter check

    __table_args__ = (UniqueConstraint("source_id", "remote_id", name="uq_series_source_remote"),)


class ChapterSource(Base):
    """Where a chapter can be downloaded from."""

    __tablename__ = "chapter_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id", ondelete="CASCADE"))
    remote_id: Mapped[str] = mapped_column(String(500))
    group_name: Mapped[str | None] = mapped_column(String(500))
    page_count: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (UniqueConstraint("source_id", "remote_id", name="uq_chapter_source_remote"),)


class AppSetting(Base):
    """Server-wide settings an admin can change in the web app (key -> JSON value)."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ImportInbox(Base):
    """A downloaded file Honkura could not match confidently: waits for a person to say what it is (T4)."""

    __tablename__ = "import_inbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("user.id", ondelete="SET NULL"), index=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job.id", ondelete="SET NULL"))
    path: Mapped[str] = mapped_column(String(1000))  # relative to data/, under inbox/
    original_name: Mapped[str] = mapped_column(String(1000))
    format: Mapped[str] = mapped_column(String(16))
    size: Mapped[int] = mapped_column(Integer, default=0)
    guessed_title: Mapped[str | None] = mapped_column(String(500))
    guessed_authors: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str | None] = mapped_column(String(1000))
    candidates: Mapped[list] = mapped_column(JSON, default=list)  # online matches to pick from
    state: Mapped[str] = mapped_column(String(16), default="pending")  # pending, imported, discarded
    book_id: Mapped[int | None] = mapped_column(ForeignKey("book.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class NovelPlugin(Base):
    """A novel plugin (LNReader format) installed on this server. The code lives in data/config/plugins/novel/."""

    __tablename__ = "novel_plugin"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    site: Mapped[str | None] = mapped_column(String(500))
    lang: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(64))
    repo_url: Mapped[str | None] = mapped_column(String(1000))
    icon_url: Mapped[str | None] = mapped_column(String(1000))
    installed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
