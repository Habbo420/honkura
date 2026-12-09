"""Comic archives: read CBZ/CBR pages and ComicInfo.xml, write clean CBZ files."""

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .naming import format_number, natural_key

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp", ".jxl"}
MAX_PAGES = 5000
MAX_PAGE_BYTES = 100 * 1024 * 1024  # one image
MAX_TOTAL_BYTES = 4 * 1024 * 1024 * 1024  # whole archive, uncompressed

MEDIA_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".bmp": "image/bmp", ".jxl": "image/jxl",
}

# First bytes of each image type, so a renamed non-image is caught.
_MAGIC = (
    (b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"GIF8", ".gif"),
    (b"BM", ".bmp"), (b"\xff\x0a", ".jxl"), (b"\x00\x00\x00\x0cJXL ", ".jxl"),
)


class ComicError(Exception):
    """The file is not a usable comic archive. The message is shown to the user."""


def sniff_image(data: bytes) -> str | None:
    """Return the real image extension from the file's first bytes, or None."""
    for magic, ext in _MAGIC:
        if data.startswith(magic):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


@dataclass
class ComicInfo:
    series: str | None = None
    number: float | None = None
    volume: int | None = None
    title: str | None = None
    writer: str | None = None
    summary: str | None = None
    language: str | None = None
    tags: list[str] = field(default_factory=list)


def parse_comicinfo(data: bytes) -> ComicInfo:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return ComicInfo()

    def text(tag: str) -> str | None:
        el = root.find(tag)
        return el.text.strip() if el is not None and el.text and el.text.strip() else None

    info = ComicInfo(series=text("Series"), title=text("Title"), writer=text("Writer"),
                     summary=text("Summary"), language=text("LanguageISO"))
    try:
        info.number = float(text("Number")) if text("Number") else None
    except ValueError:
        pass
    try:
        info.volume = int(text("Volume")) if text("Volume") else None
    except ValueError:
        pass
    tags = []
    for tag in ("Genre", "Tags"):
        for part in (text(tag) or "").split(","):
            if part.strip() and part.strip() not in tags:
                tags.append(part.strip())
    info.tags = tags
    return info


@dataclass
class ComicPages:
    pages: list[tuple[str, bytes]]  # (extension, image bytes) in reading order
    info: ComicInfo


def _collect(names_sizes: list[tuple[str, int]], read) -> ComicPages:
    """Pick image entries, check limits, read them in natural order."""
    images = []
    total = 0
    comicinfo = None
    for name, size in names_sizes:
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        if name.startswith("__MACOSX/") or base.startswith("."):
            continue
        if base.lower() == "comicinfo.xml":
            comicinfo = name
            continue
        if Path(base).suffix.lower() not in IMAGE_EXTS:
            continue
        if size > MAX_PAGE_BYTES:
            raise ComicError(f"A page is larger than {MAX_PAGE_BYTES // 2**20} MB.")
        total += size
        images.append(name)
    if not images:
        raise ComicError("No images found in the archive.")
    if len(images) > MAX_PAGES:
        raise ComicError(f"More than {MAX_PAGES} pages.")
    if total > MAX_TOTAL_BYTES:
        raise ComicError("The archive is too large once unpacked.")

    images.sort(key=natural_key)
    pages = []
    for name in images:
        data = read(name)
        if len(data) > MAX_PAGE_BYTES:
            raise ComicError("A page is larger than its archive said.")
        ext = sniff_image(data)
        if ext is None:
            continue  # not really an image; skip it
        pages.append((ext, data))
    if not pages:
        raise ComicError("None of the images in the archive could be read.")
    info = parse_comicinfo(read(comicinfo)) if comicinfo else ComicInfo()
    return ComicPages(pages=pages, info=info)


def read_comic(path: Path) -> ComicPages:
    """Read a CBZ or CBR (many .cbr files are really zip files, so check the content)."""
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                entries = [(i.filename, i.file_size) for i in zf.infolist() if not i.is_dir()]
                return _collect(entries, zf.read)
        except (zipfile.BadZipFile, OSError, RuntimeError) as e:  # RuntimeError: encrypted
            raise ComicError(f"The zip archive is damaged or locked ({e}).") from e

    try:
        import rarfile
    except ImportError as e:  # pragma: no cover
        raise ComicError("RAR support is not installed on the server.") from e
    if not rarfile.is_rarfile(path):
        raise ComicError("This is not a zip or rar archive.")
    try:
        with rarfile.RarFile(path) as rf:
            entries = [(i.filename, i.file_size) for i in rf.infolist() if not i.is_dir()]
            return _collect(entries, rf.read)
    except rarfile.RarCannotExec as e:
        raise ComicError("The server has no tool to unpack RAR files (install unar or 7-Zip).") from e
    except (rarfile.Error, OSError) as e:
        raise ComicError(f"The rar archive is damaged or locked ({e}).") from e


def comicinfo_xml(series: str, number: float, title: str | None, language: str | None,
                  writer: str | None = None, page_count: int = 0) -> bytes:
    parts = ['<?xml version="1.0" encoding="utf-8"?>', "<ComicInfo>"]
    parts.append(f"  <Series>{escape(series)}</Series>")
    parts.append(f"  <Number>{format_number(number)}</Number>")
    if title:
        parts.append(f"  <Title>{escape(title)}</Title>")
    if writer:
        parts.append(f"  <Writer>{escape(writer)}</Writer>")
    if language:
        parts.append(f"  <LanguageISO>{escape(language)}</LanguageISO>")
    parts.append(f"  <PageCount>{page_count}</PageCount>")
    parts.append("</ComicInfo>")
    return "\n".join(parts).encode()


def write_cbz(target: Path, pages: list[tuple[str, bytes]], comicinfo: bytes) -> None:
    """Pages become 001.jpg, 002.png ... Images are already compressed, so store them as-is."""
    width = max(3, len(str(len(pages))))
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as zf:
        for i, (ext, data) in enumerate(pages, start=1):
            zf.writestr(f"{i:0{width}d}{ext}", data)
        zf.writestr("ComicInfo.xml", comicinfo, compress_type=zipfile.ZIP_DEFLATED)


def list_pages(path: Path) -> list[str]:
    """Image entry names of an imported CBZ, in reading order."""
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if Path(n).suffix.lower() in IMAGE_EXTS and not n.endswith("/")]
    names.sort(key=natural_key)
    return names
