"""Command line: `honkura serve`, `honkura reset-password NAME` and `honkura pdf-covers`."""

import argparse
import getpass
import logging
import sys
from pathlib import Path

from sqlalchemy import select


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="honkura", description="Honkura reading server")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="run the server (the default)")
    reset = sub.add_parser("reset-password", help="set a new password for an account (for a lost admin password)")
    reset.add_argument("username")
    sub.add_parser("pdf-covers", help="use the first page as the cover for PDF books that have none, "
                                      "or only Calibre's plain title card")
    sub.add_parser("backup", help="make a database backup now (into data/backups)")
    restore = sub.add_parser("restore", help="put a database backup back (stop the server first)")
    restore.add_argument("file", help="a file from data/backups, for example honkura-20260101-030000.db.gz")
    args = parser.parse_args(argv)

    from .config import get_settings
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)  # hide routine migration chatter

    if args.cmd == "reset-password":
        return _reset_password(settings, args.username)
    if args.cmd in ("backup", "restore"):
        from . import backup
        try:
            if args.cmd == "backup":
                print(f"Saved {backup.make_backup(settings)}")
            else:
                print(backup.restore(settings, Path(args.file)))
        except backup.BackupError as e:
            print(str(e), file=sys.stderr)
            return 1
        return 0
    if args.cmd == "pdf-covers":
        return _pdf_covers(settings)

    import uvicorn
    from .main import create_app
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, proxy_headers=True)
    return 0


def _reset_password(settings, username: str) -> int:
    from . import security
    from .db import Database, run_migrations
    from .models import User
    from .storage import ensure_layout

    ensure_layout(settings)
    db = Database(settings)
    run_migrations(db.engine)
    with db.SessionLocal() as s:
        user = s.scalar(select(User).where(User.username == username.lower()))
        if user is None:
            print(f"No account called {username!r}.", file=sys.stderr)
            return 1
        pw = getpass.getpass("New password (8+ characters): ")
        if len(pw) < 8 or pw != getpass.getpass("Again: "):
            print("Passwords too short or did not match.", file=sys.stderr)
            return 1
        user.password_hash = security.hash_password(pw)
        user.disabled = False
        security.delete_user_sessions(s, user.id)
        s.commit()
    print(f"Password changed for {username}.")
    return 0


def _pdf_covers(settings) -> int:
    from datetime import UTC, datetime

    from .convert import _cover_from_pdf
    from .db import Database, run_migrations
    from .models import Book, BookFile, Job
    from .storage import data_path, ensure_layout

    ensure_layout(settings)
    db = Database(settings)
    run_migrations(db.engine)
    fixed = 0
    with db.SessionLocal() as s:
        converted = set(s.scalars(select(Job.book_id).where(Job.kind == "convert", Job.state == "done")))
        for pdf in s.scalars(select(BookFile).where(BookFile.format == "pdf")).all():
            book = s.get(Book, pdf.book_id)
            # Books whose EPUB came from our own conversion got Calibre's title card as a cover.
            if book.cover_path and book.id not in converted:
                continue
            if _cover_from_pdf(settings, book, data_path(settings, pdf.file_path)):
                book.updated_at = datetime.now(UTC)  # new cover link, so browsers fetch it again
                fixed += 1
                print(f"Cover updated: {book.title}")
        s.commit()
    print(f"{fixed} cover(s) updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
