"""Book details from Open Library (free, no key), and deciding whether a downloaded file is
a confident match or should wait in the Import inbox.

Confident means: the file itself names its title and author (a proper EPUB), or Open Library
has a book whose title is almost the same as our guess (and whose author matches, when we
have one). Everything else goes to the inbox with the best matches to choose from."""

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from .files.epub import BookInfo
from .sources.base import SourceError, _describe

OPEN_LIBRARY = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org"
TITLE_MATCH = 0.9  # how close a title must be (0..1) to import without asking
AUTHOR_MATCH = 0.8


@dataclass
class Candidate:
    key: str  # Open Library work id, e.g. /works/OL45804W
    title: str
    subtitle: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    cover_id: int | None = None
    isbn: str | None = None
    language: str | None = None
    subjects: list[str] = field(default_factory=list)
    score: float = 0.0

    def dict(self) -> dict:
        return asdict(self)

    @property
    def cover_url(self) -> str | None:
        return f"{COVERS}/b/id/{self.cover_id}-L.jpg" if self.cover_id else None


# ---------- guessing from a file name ----------

_JUNK = re.compile(
    r"\(\s*(?:pdfdrive|z-lib(?:rary)?|libgen|project gutenberg|gutenberg|internet archive|archive\.org|ebook|retail|epub|pdf|mobi|azw3|v\d[\d.]*|\d{4}|[a-z]{2})\s*\)"
    r"|\[(?:[^\]]*)\]|\{[^}]*\}"
    r"|\b(?:epub|pdf|mobi|azw3|retail|ebook|e-book|true pdf|scan(?:ned)?|ocr|\d{6,})\b",
    re.IGNORECASE)


def guess_from_name(name: str) -> tuple[str, list[str]]:
    """'Jane Austen - Pride and Prejudice (1813) [EPUB].epub' -> ('Pride and Prejudice', ['Jane Austen'])."""
    stem = Path(name).stem
    stem = re.sub(r"[._]+", " ", stem)
    stem = _JUNK.sub(" ", stem)
    stem = re.sub(r"\(\s*\)|\s{2,}", " ", stem).strip(" -_,")
    authors: list[str] = []
    if " - " in stem:
        left, right = (p.strip() for p in stem.split(" - ", 1))
        # "Author - Title" is the common order; "Title - Author" also happens. Guess by shape:
        # a short left part with 2-4 capitalised words looks like a name.
        if left and right and _looks_like_name(left) and not _looks_like_name(right):
            authors, stem = [left], right
        elif left and right and _looks_like_name(right) and not _looks_like_name(left):
            authors, stem = [right], left
        elif left and right:
            authors, stem = [left], right
    if not authors:
        m = re.match(r"^(.+?)\s+by\s+(.+)$", stem, re.IGNORECASE)  # "Moby Dick by Herman Melville"
        if m and _looks_like_name(m.group(2)):
            stem, authors = m.group(1), [m.group(2)]
    stem = re.sub(r"\s*\(?\b(1[5-9]|20)\d{2}\b\)?\s*$", "", stem).strip(" -_,")  # a trailing year
    return stem or Path(name).stem, authors


def _looks_like_name(s: str) -> bool:
    words = s.replace(",", " ").split()
    return 1 < len(words) <= 4 and all(w[:1].isupper() or w in ("de", "van", "von", "la", "le") for w in words)


# ---------- comparing ----------


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = s.split(":")[0]  # ignore subtitles
    s = re.sub(r"^(the|a|an)\s+", "", s.strip())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _author_score(ours: list[str], theirs: list[str]) -> float:
    if not ours or not theirs:
        return 0.0

    def surname(n: str) -> str:
        n = n.strip()
        if "," in n:  # "Austen, Jane"
            return _norm(n.split(",")[0])
        return _norm(n.split()[-1]) if n.split() else ""
    best = 0.0
    for a in ours:
        for b in theirs:
            best = max(best, similarity(a, b), 1.0 if surname(a) and surname(a) == surname(b) else 0.0)
    return best


def title_similarity(title: str, c: Candidate) -> float:
    full = f"{c.title} {c.subtitle}" if c.subtitle else c.title
    return max(similarity(title, c.title), SequenceMatcher(None, _norm_full(title), _norm_full(full)).ratio())


def _norm_full(s: str) -> str:
    """Like _norm, but keeps the subtitle."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^(the|a|an)\s+", "", s.strip())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def score(title: str, authors: list[str], c: Candidate) -> float:
    t = title_similarity(title, c)
    if authors:
        return t * (0.7 + 0.3 * _author_score(authors, c.authors))
    return t


# ---------- Open Library ----------


async def search(http: httpx.AsyncClient, title: str, authors: list[str] | None = None, limit: int = 8,
                 free_text: bool = False) -> list[Candidate]:
    params = {"limit": str(limit),
              "fields": "key,title,subtitle,author_name,first_publish_year,cover_i,isbn,language,subject"}
    if free_text:
        params["q"] = " ".join([title, *(authors or [])[:1]])
    else:
        params["title"] = title
        if authors:
            params["author"] = authors[0]
    try:
        r = await http.get(f"{OPEN_LIBRARY}/search.json", params=params, timeout=30)
        r.raise_for_status()
        docs = r.json().get("docs") or []
    except (httpx.HTTPError, ValueError) as e:
        raise SourceError(f"Could not reach Open Library ({_describe(e)}).") from e
    out = []
    for d in docs:
        c = Candidate(key=d.get("key") or "", title=d.get("title") or "", subtitle=d.get("subtitle"),
                      authors=d.get("author_name") or [],
                      year=d.get("first_publish_year"), cover_id=d.get("cover_i"),
                      isbn=(d.get("isbn") or [None])[0], language=(d.get("language") or [None])[0],
                      subjects=(d.get("subject") or [])[:8])
        c.score = round(score(title, authors or [], c), 3)
        out.append(c)
    out.sort(key=lambda c: c.score, reverse=True)
    return out


async def details(http: httpx.AsyncClient, c: Candidate) -> BookInfo:
    """Turn a chosen match into book details, with its description and cover when available."""
    summary = None
    if c.key.startswith("/works/"):
        try:
            r = await http.get(f"{OPEN_LIBRARY}{c.key}.json", timeout=30)
            if r.status_code == 200:
                desc = r.json().get("description")
                summary = desc.get("value") if isinstance(desc, dict) else desc
        except (httpx.HTTPError, ValueError):
            pass
    cover = None
    if c.cover_url:
        try:
            r = await http.get(c.cover_url, timeout=30)
            if r.status_code == 200 and len(r.content) > 1000:  # Open Library sends a 1x1 gif when it has none
                cover = r.content
        except httpx.HTTPError:
            pass
    lang = {"eng": "en", "fre": "fr", "ger": "de", "spa": "es", "ita": "it", "jpn": "ja", "dut": "nl",
            "por": "pt", "rus": "ru", "chi": "zh"}.get(c.language or "", None)
    return BookInfo(title=c.title, authors=c.authors[:3], summary=summary, isbn=c.isbn, language=lang,
                    tags=[s for s in c.subjects if len(s) < 40][:6], cover=cover)


@dataclass
class Decision:
    confident: bool
    title: str
    authors: list[str]
    reason: str
    best: Candidate | None = None
    candidates: list[Candidate] = field(default_factory=list)


async def decide(http: httpx.AsyncClient, file_title: str | None, file_authors: list[str],
                 file_name: str) -> Decision:
    """Is this file a confident match? The file's own metadata first, then Open Library."""
    if file_title and file_authors:
        return Decision(True, file_title, file_authors, "The file names its title and author.")
    name_title, name_authors = guess_from_name(file_name)
    title = file_title or name_title
    authors = file_authors or name_authors
    try:
        found = await search(http, title, authors)
        if not found and authors:
            found = await search(http, title)
        if not found:
            found = await search(http, title, authors, free_text=True)
    except SourceError as e:
        return Decision(False, title, authors, f"{e} Check the details by hand.")
    best = found[0] if found else None
    # "Title - Author" and "Author - Title" look alike: if the guess did not match, try it the other way round.
    if (not file_title and len(authors) == 1 and (not best or title_similarity(title, best) < TITLE_MATCH)):
        try:
            swapped = await search(http, authors[0], [title])
        except SourceError:
            swapped = []
        if swapped and title_similarity(authors[0], swapped[0]) >= TITLE_MATCH and \
                _author_score([title], swapped[0].authors) >= AUTHOR_MATCH:
            title, authors, found, best = authors[0], [title], swapped, swapped[0]
    # Without an author to compare, ask for an (almost) exact title.
    needed = TITLE_MATCH if authors else 0.97
    if best and title_similarity(title, best) >= needed and (
            not authors or _author_score(authors, best.authors) >= AUTHOR_MATCH):
        return Decision(True, best.title, best.authors[:3], f"Matched on Open Library ({best.key}).", best, found[:5])
    if best:
        why = f"The closest Open Library match, “{best.title}”, is not close enough to be sure."
    else:
        why = "Open Library has nothing with this title."
    return Decision(False, title, authors, why, None, found[:5])
