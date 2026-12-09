"""Daily database backups (plan: "Daily database dump").

Copies go to data/backups, so backing up the data folder covers the database too. They are made with
SQLite's own online backup, which is safe while the server is running, checked, then compressed.
"""

import gzip
import logging
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import appsettings
from .config import Settings

log = logging.getLogger("honkura.backup")
PREFIX = "honkura-"
SUFFIX = ".db.gz"
TICK_SECONDS = 600


class BackupError(Exception):
    """Shown to the person running the command or the admin."""


def folder(settings: Settings) -> Path:
    p = settings.data_dir / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def list_backups(settings: Settings) -> list[Path]:
    """Newest first."""
    return sorted(folder(settings).glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: p.name, reverse=True)


def make_backup(settings: Settings) -> Path:
    out = folder(settings)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    final = out / f"{PREFIX}{stamp}{SUFFIX}"
    plain = out / f".{PREFIX}{stamp}.tmp"
    tmp_gz = out / f".{PREFIX}{stamp}.gz.tmp"
    try:
        src = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=30)
        dst = sqlite3.connect(plain)
        try:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BackupError("The copy of the database did not pass its check, so it was not kept.")
        finally:
            dst.close()
            src.close()
        with open(plain, "rb") as f_in, gzip.open(tmp_gz, "wb", compresslevel=6) as f_out:
            shutil.copyfileobj(f_in, f_out)
        tmp_gz.replace(final)  # a half-written backup never appears in the list
    except sqlite3.Error as e:
        raise BackupError(f"Could not read the database: {e}") from e
    finally:
        plain.unlink(missing_ok=True)
        tmp_gz.unlink(missing_ok=True)
    return final


def prune(settings: Settings, keep: int) -> int:
    old = list_backups(settings)[max(keep, 1):]
    for p in old:
        p.unlink(missing_ok=True)
    return len(old)


def restore(settings: Settings, file: Path) -> str:
    """Replace the database with a backup. The server must be stopped."""
    if not file.is_file():
        alt = folder(settings) / file.name
        if not alt.is_file():
            raise BackupError(f"No such backup file: {file}")
        file = alt
    tmp = settings.db_path.with_suffix(".restoring")
    try:
        with gzip.open(file, "rb") as f_in, open(tmp, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
        check = sqlite3.connect(tmp)
        try:
            ok = check.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            check.close()
    except (OSError, sqlite3.Error, EOFError) as e:
        tmp.unlink(missing_ok=True)
        raise BackupError(f"That file is not a usable backup: {e}") from e
    if not ok:
        tmp.unlink(missing_ok=True)
        raise BackupError("That backup is damaged.")
    settings.db_dir.mkdir(parents=True, exist_ok=True)
    kept = None
    if settings.db_path.exists():
        kept = settings.db_path.with_name(f"honkura.db.before-restore-{int(time.time())}")
        shutil.move(settings.db_path, kept)
    for ext in ("-wal", "-shm"):
        Path(f"{settings.db_path}{ext}").unlink(missing_ok=True)
    tmp.replace(settings.db_path)
    return f"Restored {file.name}." + (f" The previous database was kept as {kept.name}." if kept else "")


def latest_time(settings: Settings) -> float | None:
    found = list_backups(settings)
    return found[0].stat().st_mtime if found else None


class BackupRunner:
    """Background thread: makes a backup when the newest one is older than the chosen interval."""

    def __init__(self, settings: Settings, session_factory):
        self.settings = settings
        self.Session = session_factory
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="backups", daemon=True)
        self.running = False
        self.last_error: str | None = None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=10)

    def run_now(self) -> Path:
        """A manual backup (admin button); also trims old ones."""
        return self._make()

    def _make(self) -> Path:
        self.running = True
        try:
            with self.Session() as db:
                conf = appsettings.get(db, self.settings, "backup")
            path = make_backup(self.settings)
            prune(self.settings, int(conf["keep"]))
            self.last_error = None
            log.info("Database backup saved: %s", path.name)
            return path
        except BackupError as e:
            self.last_error = str(e)
            raise
        finally:
            self.running = False

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                with self.Session() as db:
                    conf = appsettings.get(db, self.settings, "backup")
                last = latest_time(self.settings)
                if conf["enabled"] and (last is None or time.time() - last >= conf["every_hours"] * 3600):
                    self._make()
            except Exception as e:  # never let the thread die
                self.last_error = str(e)
                log.exception("Backup failed")
            self._wake.wait(TICK_SECONDS)
            self._wake.clear()
