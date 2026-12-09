"""PDF -> EPUB conversion, like Calibre's "Convert books".

Two engines:
- calibre: Calibre's own `ebook-convert`, used when it is installed. Best results:
  keeps images, finds chapters, removes headers and footers.
- builtin: Honkura's own text converter (pdfminer). Works everywhere, keeps the text
  and paragraphs and turns larger text into headings, but leaves out images.

PDFs are page layouts, not flowing text, so no converter is perfect. Scanned PDFs
(pictures of pages) have no text to convert at all.
"""

import html
import os
import re
import shutil
import statistics
import subprocess
import uuid
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

CALIBRE_TIMEOUT = 60 * 60  # seconds
PAGES_PER_FILE = 15  # builtin: split the book into parts so readers stay fast


class ConvertError(Exception):
    """Conversion failed. The message is shown to the user."""


def calibre_path() -> str | None:
    return shutil.which("ebook-convert")


@dataclass
class Meta:
    title: str
    authors: list[str]
    language: str | None = None
    cover: Path | None = None


ProgressFn = Callable[[float, str], None]


def convert(src: Path, dst: Path, meta: Meta, engine: str = "auto", progress: ProgressFn | None = None) -> str:
    """Convert src (PDF) to dst (EPUB). Returns the engine used."""
    progress = progress or (lambda pct, msg: None)
    if engine not in ("auto", "calibre", "builtin"):
        raise ConvertError(f"Unknown converter {engine!r}.")
    use_calibre = engine == "calibre" or (engine == "auto" and calibre_path())
    if use_calibre:
        if not calibre_path():
            raise ConvertError("Calibre is not installed on the server.")
        _calibre(src, dst, meta, progress)
        return "calibre"
    _builtin(src, dst, meta, progress)
    return "builtin"


# ---------- calibre ----------


def _calibre(src: Path, dst: Path, meta: Meta, progress: ProgressFn) -> None:
    cmd = [calibre_path(), str(src), str(dst), "--title", meta.title,
           "--enable-heuristics", "--pdf-header-skip", "-1", "--pdf-footer-skip", "-1"]
    if meta.authors:
        cmd += ["--authors", " & ".join(meta.authors)]
    if meta.language:
        cmd += ["--language", meta.language]
    if meta.cover and meta.cover.is_file():
        cmd += ["--cover", str(meta.cover)]
    else:
        cmd += ["--no-default-epub-cover"]  # otherwise Calibre draws a plain title card
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    progress(1, "Converting with Calibre")
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
                                errors="replace")
    except OSError as e:
        raise ConvertError(f"Could not start Calibre ({e}).") from e
    tail: list[str] = []
    try:
        for line in proc.stdout:  # calibre prints lines like "34% Running transforms on e-book..."
            tail = (tail + [line.rstrip()])[-20:]
            m = re.match(r"\s*(\d{1,3})%\s+(.*)", line)
            if m:
                progress(min(99, float(m.group(1))), m.group(2).strip()[:200])
        proc.wait(timeout=CALIBRE_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise ConvertError("Calibre took longer than an hour and was stopped.")
    if proc.returncode != 0 or not dst.is_file():
        detail = next((t for t in reversed(tail) if t.strip()), "no output")
        raise ConvertError(f"Calibre could not convert this PDF: {detail[:300]}")


# ---------- builtin ----------


@dataclass
class _Block:
    kind: str  # "h" or "p"
    text: str


def _page_blocks(layout_pages) -> list[list[_Block]]:
    """Text boxes per page -> paragraphs and headings, with page numbers and
    lines repeated on most pages (running headers and footers) removed."""
    from pdfminer.layout import LTChar, LTTextContainer, LTTextLine

    raw: list[list[tuple[str, float]]] = []
    sizes: list[float] = []
    for page in layout_pages:
        boxes = []

        def flush(lines, line_sizes):
            text = _join_lines(lines)
            if text:
                boxes.append((text, statistics.median(line_sizes) if line_sizes else 0))

        for element in page:
            if not isinstance(element, LTTextContainer):
                continue
            # A text box can mix a heading with body text; split it where the font size changes.
            lines, line_sizes, current = [], [], None
            for line in element:
                if not isinstance(line, LTTextLine):
                    continue
                chars = [c.size for c in line if isinstance(c, LTChar)]
                size = statistics.median(chars) if chars else (current or 0)
                if current and size and abs(size - current) > current * 0.2:
                    flush(lines, line_sizes)
                    lines, line_sizes = [], []
                lines.append(line.get_text().rstrip("\n"))
                line_sizes += chars
                sizes += chars
                current = size
            flush(lines, line_sizes)
        raw.append(boxes)

    body = statistics.median(sizes) if sizes else 0
    # Running headers/footers: identical short text on at least half the pages.
    counts = Counter(t for boxes in raw for t in {t for t, _ in boxes if len(t) < 120})
    repeated = {t for t, n in counts.items() if len(raw) >= 4 and n >= len(raw) / 2}

    pages = []
    for boxes in raw:
        blocks = []
        for text, size in boxes:
            if text in repeated or re.fullmatch(r"[\divxlcIVXLC\s\-–—.|/]{1,12}", text):
                continue  # page numbers and running heads
            heading = body and size >= body * 1.25 and len(text) < 200
            blocks.append(_Block("h" if heading else "p", text))
        pages.append(blocks)
    return pages


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in (ln.strip() for ln in lines):
        if not line:
            continue
        if out.endswith("-") and line[:1].islower():
            out = out[:-1] + line  # re-join a word hyphenated across lines
        elif out:
            out += " " + line
        else:
            out = line
    return re.sub(r"\s+", " ", out).strip()


def _merge_split_paragraphs(blocks: list[_Block]) -> list[_Block]:
    """A paragraph cut by a page break continues on the next page in lower case."""
    merged: list[_Block] = []
    for b in blocks:
        prev = merged[-1] if merged else None
        if (prev and prev.kind == "p" and b.kind == "p" and prev.text[-1:] not in ".!?:\"'”’)"
                and b.text[:1].islower()):
            prev.text = (prev.text[:-1] if prev.text.endswith("-") else prev.text + " ") + b.text
        else:
            merged.append(_Block(b.kind, b.text))
    return merged


def _builtin(src: Path, dst: Path, meta: Meta, progress: ProgressFn) -> None:
    try:
        from pdfminer.high_level import extract_pages
        from pdfminer.layout import LAParams
        from pdfminer.pdfpage import PDFPage
    except ImportError as e:  # pragma: no cover
        raise ConvertError("The built-in converter is not installed (pdfminer.six).") from e

    try:
        with open(src, "rb") as f:
            total = sum(1 for _ in PDFPage.get_pages(f)) or 1
        layout_pages = []
        for i, page in enumerate(extract_pages(src, laparams=LAParams())):
            layout_pages.append(page)
            progress(90 * (i + 1) / total, f"Reading page {i + 1} of {total}")
    except Exception as e:  # pdfminer raises many different errors for broken files
        raise ConvertError(f"Could not read this PDF ({type(e).__name__}).") from e

    pages = _page_blocks(layout_pages)
    if not any(pages):
        raise ConvertError("This PDF has no text to convert. It is probably scanned pages (pictures of text).")

    # Group pages into parts; headings become table-of-contents entries.
    parts: list[list[_Block]] = []
    for start in range(0, len(pages), PAGES_PER_FILE):
        part = _merge_split_paragraphs([b for page in pages[start:start + PAGES_PER_FILE] for b in page])
        if part:
            parts.append(part)
    progress(95, "Writing EPUB")
    write_epub(dst, meta, parts)


# ---------- EPUB writer ----------


def _xhtml(title: str, body: str, lang: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{lang}" lang="{lang}">\n<head><meta charset="utf-8"/><title>{html.escape(title)}</title>'
            f'<link rel="stylesheet" href="style.css"/></head>\n<body>\n{body}\n</body>\n</html>\n')


def write_epub(dst: Path, meta: Meta, parts: list[list[_Block]]) -> None:
    lang = html.escape(meta.language or "en")
    book_id = f"urn:uuid:{uuid.uuid4()}"
    title = html.escape(meta.title)
    toc: list[tuple[str, str]] = []  # (href#anchor, label)
    files: list[tuple[str, str]] = []

    for n, part in enumerate(parts, start=1):
        name = f"part{n:03d}.xhtml"
        body = []
        for i, b in enumerate(part):
            text = html.escape(b.text)
            if b.kind == "h":
                anchor = f"h{i}"
                body.append(f'<h2 id="{anchor}">{text}</h2>')
                toc.append((f"{name}#{anchor}", b.text[:120]))
            else:
                body.append(f"<p>{text}</p>")
        files.append((name, _xhtml(meta.title, "\n".join(body), lang)))
    if not toc:
        toc = [(name, f"Part {n}") for n, (name, _) in enumerate(files, start=1)]

    cover = meta.cover if meta.cover and meta.cover.is_file() else None
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
                '<item id="css" href="style.css" media-type="text/css"/>']
    if cover:
        manifest.append('<item id="cover-img" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>')
    manifest += [f'<item id="p{n}" href="{name}" media-type="application/xhtml+xml"/>'
                 for n, (name, _) in enumerate(files, start=1)]
    spine = "".join(f'<itemref idref="p{n}"/>' for n in range(1, len(files) + 1))
    authors = "".join(f"<dc:creator>{html.escape(a)}</dc:creator>" for a in meta.authors)
    from datetime import datetime, timezone
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
 <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:identifier id="bookid">{book_id}</dc:identifier>
  <dc:title>{title}</dc:title>{authors}
  <dc:language>{lang}</dc:language>
  <meta property="dcterms:modified">{modified}</meta>
  {'<meta name="cover" content="cover-img"/>' if cover else ''}
 </metadata>
 <manifest>{''.join(manifest)}</manifest>
 <spine toc="ncx">{spine}</spine>
</package>"""

    nav_items = "".join(f'<li><a href="{h}">{html.escape(label)}</a></li>' for h, label in toc)
    nav = _xhtml("Contents", f'<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>{nav_items}</ol></nav>', lang)
    points = "".join(
        f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>{html.escape(label)}</text></navLabel>'
        f'<content src="{h}"/></navPoint>' for i, (h, label) in enumerate(toc, start=1))
    ncx = (f'<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           f'<head><meta name="dtb:uid" content="{book_id}"/></head><docTitle><text>{title}</text></docTitle>'
           f'<navMap>{points}</navMap></ncx>')
    css = "body{line-height:1.5}p{margin:0 0 .8em;text-indent:0}h2{margin:1.5em 0 .6em}"

    container = ('<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles></container>')
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)  # must be first
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/nav.xhtml", nav)
        zf.writestr("OEBPS/toc.ncx", ncx)
        zf.writestr("OEBPS/style.css", css)
        if cover:
            zf.write(cover, "OEBPS/cover.jpg")
        for name, content in files:
            zf.writestr(f"OEBPS/{name}", content)
