"""Read title, authors, cover and other details from an EPUB file."""

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

MAX_XML_BYTES = 5 * 1024 * 1024
MAX_COVER_BYTES = 30 * 1024 * 1024


class EpubError(Exception):
    """The file is not a usable EPUB. The message is shown to the user."""


@dataclass
class BookInfo:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    language: str | None = None
    summary: str | None = None
    publisher: str | None = None
    isbn: str | None = None
    tags: list[str] = field(default_factory=list)
    series_name: str | None = None
    series_index: float | None = None
    rating: int | None = None
    cover: bytes | None = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el: ET.Element, name: str) -> str | None:
    for key, value in el.attrib.items():
        if _local(key) == name:
            return value
    return None


def _read_small(zf: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > limit:
        raise EpubError(f"{name} inside the EPUB is too large.")
    return zf.read(info)


def _strip_html(text: str) -> str:
    text = re.sub(r"<(br|/p|/div)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


_ISBN = re.compile(r"(97[89]\d{10}|\d{9}[\dXx])")


def read_epub(path: Path) -> BookInfo:
    if not zipfile.is_zipfile(path):
        raise EpubError("This is not an EPUB file (it is not a zip archive).")
    try:
        with zipfile.ZipFile(path) as zf:
            return _read(zf)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError) as e:
        raise EpubError(f"The EPUB is damaged ({e}).") from e


def _read(zf: zipfile.ZipFile) -> BookInfo:
    container = ET.fromstring(_read_small(zf, "META-INF/container.xml", MAX_XML_BYTES))
    rootfile = next((el for el in container.iter() if _local(el.tag) == "rootfile"), None)
    if rootfile is None or not rootfile.get("full-path"):
        raise EpubError("The EPUB has no package file.")
    opf_path = rootfile.get("full-path")
    opf = ET.fromstring(_read_small(zf, opf_path, MAX_XML_BYTES))
    opf_dir = posixpath.dirname(opf_path)

    info = BookInfo()
    metadata = next((el for el in opf if _local(el.tag) == "metadata"), None)
    manifest = next((el for el in opf if _local(el.tag) == "manifest"), None)
    items = list(manifest) if manifest is not None else []

    cover_id = None
    collection_ids: dict[str, str] = {}
    if metadata is not None:
        for el in metadata:
            name = _local(el.tag)
            value = (el.text or "").strip()
            if name == "title" and value and not info.title:
                info.title = value
            elif name == "creator" and value:
                role = _attr(el, "role")
                if role in (None, "aut") and value not in info.authors:
                    info.authors.append(value)
            elif name == "language" and value and not info.language:
                info.language = value
            elif name == "description" and value and not info.summary:
                info.summary = _strip_html(value)
            elif name == "publisher" and value and not info.publisher:
                info.publisher = value
            elif name == "subject" and value and value not in info.tags:
                info.tags.append(value)
            elif name == "identifier" and value and not info.isbn:
                digits = re.sub(r"[\s-]", "", value)
                m = _ISBN.search(digits)
                if m and ("isbn" in value.lower() or (_attr(el, "scheme") or "").lower() == "isbn"
                          or len(digits) in (10, 13)):
                    info.isbn = m.group(1).upper()
            elif name == "meta":
                key, content = el.get("name"), el.get("content")
                prop = el.get("property")
                if key == "cover" and content:
                    cover_id = content
                elif key == "calibre:series" and content:
                    info.series_name = content
                elif key == "calibre:series_index" and content:
                    try:
                        info.series_index = float(content)
                    except ValueError:
                        pass
                elif key == "calibre:rating" and content:
                    try:
                        info.rating = max(0, min(10, round(float(content))))
                    except ValueError:
                        pass
                elif prop == "belongs-to-collection" and value:
                    collection_ids[el.get("id") or ""] = value
                    info.series_name = info.series_name or value
                elif prop == "group-position" and value:
                    refines = (el.get("refines") or "").lstrip("#")
                    if refines in collection_ids or not collection_ids:
                        try:
                            info.series_index = info.series_index or float(value)
                        except ValueError:
                            pass

    info.cover = _find_cover(zf, items, cover_id, opf_dir)
    return info


def _find_cover(zf: zipfile.ZipFile, items: list[ET.Element], cover_id: str | None, opf_dir: str) -> bytes | None:
    def is_image(el):
        return (el.get("media-type") or "").startswith("image/")

    candidates = []
    if cover_id:
        candidates += [el for el in items if el.get("id") == cover_id and is_image(el)]
    candidates += [el for el in items if "cover-image" in (el.get("properties") or "").split()]
    candidates += [el for el in items if is_image(el) and "cover" in (el.get("id", "") + el.get("href", "")).lower()]
    for el in candidates:
        href = el.get("href")
        if not href:
            continue
        name = posixpath.normpath(posixpath.join(opf_dir, unquote(href)))
        try:
            return _read_small(zf, name, MAX_COVER_BYTES)
        except (KeyError, EpubError):
            continue
    return None
