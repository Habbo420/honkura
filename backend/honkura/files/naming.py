"""Safe file and folder names, natural sorting, and guessing chapter info from file names."""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePath

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(text: str, fallback: str = "Untitled", limit: int = 120) -> str:
    """A name that is safe as one folder or file name on Linux, Windows and macOS."""
    text = unicodedata.normalize("NFC", text or "")
    text = _BAD_CHARS.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    text = text[:limit].rstrip(" .")
    if not text or text in {".", ".."}:
        text = fallback
    return text


def natural_key(text: str) -> list:
    """Sort 'page2' before 'page10'."""
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]


def format_number(number: float) -> str:
    """12.0 -> '12', 12.5 -> '12.5'."""
    return f"{number:g}" if number != int(number) else str(int(number))


def chapter_filename(number: float, language: str = "") -> str:
    """c012.cbz, c012.5.cbz, c012-en.cbz"""
    whole = int(number)
    frac = format_number(number)[len(str(whole)):] if number != whole else ""
    name = f"c{whole:03d}{frac}"
    if language:
        name += f"-{safe_name(language, limit=16)}"
    return name + ".cbz"


@dataclass
class ChapterGuess:
    series: str | None
    number: float | None
    volume: int | None
    title: str | None


_GROUP = re.compile(r"[\[(][^\])]*[\])]")  # [Group] or (2019)
_CHAPTER = re.compile(r"(?i)(?:^|[\s_\-.])(?:chapter|chap|ch|c)[\s_.#-]*(\d+(?:\.\d+)?)")
_VOLUME = re.compile(r"(?i)(?:^|[\s_\-.])(?:volume|vol|v)[\s_.#-]*(\d+)")
_LAST_NUMBER = re.compile(r"(\d+(?:\.\d+)?)(?!.*\d)")


def guess_chapter(filename: str) -> ChapterGuess:
    """Guess series name and chapter number from names like
    'One Series - Chapter 12.cbz', 'One Series v02 c011.5 [Group].cbz' or 'One Series 012.cbz'."""
    stem = PurePath(filename).stem
    clean = _GROUP.sub(" ", stem).replace("_", " ")
    clean = re.sub(r"\s+", " ", clean).strip()

    ch = _CHAPTER.search(clean)
    vol = _VOLUME.search(clean)
    number = float(ch.group(1)) if ch else None
    volume = int(vol.group(1)) if vol else None

    cut = min((m.start() for m in (ch, vol) if m), default=None)
    if cut is None:
        last = _LAST_NUMBER.search(clean)
        if last:
            number = float(last.group(1))
            cut = last.start()
    if number is None and volume is not None:
        number = float(volume)

    series = clean[:cut] if cut is not None else clean
    series = series.strip(" -_.#") or None

    title = None
    if ch:
        rest = clean[ch.end():].strip(" -_:.")
        title = rest or None
    return ChapterGuess(series=series, number=number, volume=volume, title=title)
