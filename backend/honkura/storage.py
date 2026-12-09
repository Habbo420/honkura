"""The fixed folder layout under the data folder.

data/
  manga/<Series>/cover.jpg, c001.cbz ...
  novels/<Series>/cover.jpg, c0001.html ...
  books/<Author>/<Title>/<Title>.epub, cover.jpg
  staging/   torrent and upload landing area
  inbox/     unmatched imports
  tmp/       in-progress downloads (never shown in the library)
  config/    app settings and the plugin folder
  backups/   daily copies of the database (so backing up data/ covers everything)
"""

import shutil
from pathlib import Path

from .config import Settings

SUBFOLDERS = ("manga", "novels", "books", "staging", "inbox", "tmp", "config", "config/plugins", "backups")


def ensure_layout(settings: Settings) -> None:
    for sub in SUBFOLDERS:
        (settings.data_dir / sub).mkdir(parents=True, exist_ok=True)
    settings.db_dir.mkdir(parents=True, exist_ok=True)


def data_path(settings: Settings, *parts: str) -> Path:
    """Join parts onto the data folder and refuse anything that escapes it."""
    root = settings.data_dir.resolve()
    path = root.joinpath(*parts).resolve()
    if not path.is_relative_to(root):
        raise ValueError("path escapes the data folder")
    return path


def clean_tmp(settings: Settings) -> None:
    """Remove leftovers of interrupted uploads and imports. Called on start, before anything runs."""
    for path in (settings.data_dir / "tmp").iterdir():
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
