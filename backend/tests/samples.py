"""Tiny sample files built on the fly for the tests."""

import io
import zipfile

from PIL import Image


def image(color="red", size=(60, 90), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


def cbz(pages: int = 3, comicinfo: str | None = None, names: list[str] | None = None, junk: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        names = names or [f"p{i}.png" for i in range(1, pages + 1)]
        colors = ["red", "green", "blue", "yellow", "black", "white"]
        for i, name in enumerate(names):
            zf.writestr(name, image(colors[i % len(colors)]))
        if junk:
            zf.writestr("__MACOSX/._p1.png", b"junk")
            zf.writestr("notes.txt", b"not a page")
        if comicinfo:
            zf.writestr("ComicInfo.xml", comicinfo)
    return buf.getvalue()


def epub(title="A Quiet Book", authors=("Ada Writer",), cover=True, series=None, series_index=None,
         subjects=("Fiction",), language="en", isbn="9780306406157") -> bytes:
    creators = "".join(f'<dc:creator opf:role="aut">{a}</dc:creator>' for a in authors)
    subj = "".join(f"<dc:subject>{s}</dc:subject>" for s in subjects)
    meta = ""
    if series:
        meta += f'<meta name="calibre:series" content="{series}"/>'
    if series_index is not None:
        meta += f'<meta name="calibre:series_index" content="{series_index}"/>'
    if cover:
        meta += '<meta name="cover" content="cover-img"/>'
    opf = f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
 <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
  <dc:title>{title}</dc:title>{creators}{subj}
  <dc:language>{language}</dc:language>
  <dc:identifier id="id" opf:scheme="ISBN">{isbn}</dc:identifier>
  <dc:description>&lt;p&gt;A &lt;b&gt;short&lt;/b&gt; summary.&lt;/p&gt;</dc:description>
  <dc:publisher>Small Press</dc:publisher>{meta}
 </metadata>
 <manifest>
  <item id="ch1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
  {'<item id="cover-img" href="images/My%20Cover.jpg" media-type="image/jpeg"/>' if cover else ''}
 </manifest>
 <spine><itemref idref="ch1"/></spine>
</package>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
 <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/text/ch1.xhtml", "<html><body><p>Hello.</p></body></html>")
        if cover:
            zf.writestr("OEBPS/images/My Cover.jpg", image("blue", (300, 450), "JPEG"))
    return buf.getvalue()


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def text_pdf(pages: list[list[tuple[int, str]]]) -> bytes:
    """A real PDF with text. pages = [[(font_size, line), ...], ...]; each page also gets
    a running header 'My Book' and a page number, which a converter should drop."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    pages_id = len(objects) + 1 + 2 * len(pages)  # reserved below
    for n, lines in enumerate(pages, start=1):
        y = 760
        ops = [b"BT /F1 9 Tf 72 800 Td (My Book) Tj ET"]
        for size, text in lines:
            esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1")
            ops.append(b"BT /F1 %d Tf 72 %d Td (%s) Tj ET" % (size, y, esc))
            y -= size + 8 if size > 12 else 16
        ops.append(b"BT /F1 9 Tf 300 40 Td (%d) Tj ET" % n)
        stream = b"\n".join(ops)
        content = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        page_ids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 842] /Contents %d 0 R "
                            b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (pages_id, content, font)))
    kids = b" ".join(b"%d 0 R" % i for i in page_ids)
    assert add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))) == pages_id
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    return bytes(out)


def story_pdf() -> bytes:
    return text_pdf([
        [(20, "Chapter One"), (11, "It was a quiet morning in the small town."),
         (11, "Nobody expected the letter to arrive.")],
        [(11, "The postman knocked twice and left."), (20, "Chapter Two"), (11, "Evening came slowly.")],
        [(11, "Dinner was cold."), (11, "The letter stayed on the table.")],
        [(11, "In the end, everyone forgot about it.")],
    ])
