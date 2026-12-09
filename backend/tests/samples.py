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
