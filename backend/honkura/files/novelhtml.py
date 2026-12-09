"""Clean the HTML of a novel chapter before it is stored or shown.

Plugins return whatever the website had, so the server keeps only plain reading markup:
a short list of tags, no scripts, styles, forms, frames or images, and no attributes except
safe links. The result is safe to put straight into the reader page."""

from html import escape
from html.parser import HTMLParser

ALLOWED = {"p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "em", "i", "strong", "b", "u", "s", "del", "sub",
           "sup", "blockquote", "ul", "ol", "li", "pre", "code", "span", "div", "a", "table", "thead", "tbody",
           "tr", "td", "th", "ruby", "rt", "rp"}
VOID = {"br", "hr"}
DROP_WITH_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "form",
                     "button", "select", "textarea", "head", "title"}
MAX_BYTES = 3_000_000


class _Clean(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.open: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in ALLOWED:
            return
        if tag == "a":
            href = next((v for k, v in attrs if k == "href" and v), "")
            if href.strip().lower().startswith(("http://", "https://")):
                self.out.append(f'<a href="{escape(href.strip(), quote=True)}" rel="noreferrer noopener" target="_blank">')
            else:
                self.out.append("<a>")
            self.open.append("a")
        elif tag in VOID:
            self.out.append(f"<{tag}>")
        else:
            self.out.append(f"<{tag}>")
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in ALLOWED or tag in VOID or tag not in self.open:
            return
        while self.open:  # close anything left open inside it
            top = self.open.pop()
            self.out.append(f"</{top}>")
            if top == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(data, quote=False))

    def close_all(self) -> str:
        while self.open:
            self.out.append(f"</{self.open.pop()}>")
        return "".join(self.out)


def clean_html(raw: str) -> str:
    parser = _Clean()
    parser.feed(raw[:MAX_BYTES])
    parser.close()
    html = parser.close_all().strip()
    if not html.replace("<br>", "").replace("<p></p>", "").strip():
        return ""
    # Plain text with line breaks (some plugins) becomes paragraphs.
    if "<p" not in html and "<div" not in html and "<br" not in html and "\n" in html:
        html = "".join(f"<p>{line}</p>" for line in html.split("\n") if line.strip())
    return html
