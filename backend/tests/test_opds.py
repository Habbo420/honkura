"""Phase 5: OPDS feed for reader apps."""

import base64
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from . import samples
from .test_library import API

NS = {"a": "http://www.w3.org/2005/Atom"}


def basic(name, pw):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{pw}".encode()).decode()}


def upload(admin, title, authors):
    r = admin.post(f"{API}/uploads", files={"files": (f"{title}.epub", samples.epub(title=title, authors=authors), "application/epub+zip")})
    assert r.status_code in (200, 201), r.text


def anon(admin):
    c = TestClient(admin.app)
    c.__enter__()
    return c


def test_opds_needs_login_and_lists_books(admin):
    upload(admin, "Zebra Tales", ("Ann Author",))
    upload(admin, "Apple Story", ("Bob Writer",))
    app = anon(admin)
    try:
        r = app.get("/opds")
        assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]
        assert app.get("/opds", headers=basic("boss", "wrong")).status_code == 401
        h = basic("boss", "adminpass1")
        root = ET.fromstring(app.get("/opds", headers=h).text)
        assert root.find("a:title", NS).text == "Honkura"
        books = ET.fromstring(app.get("/opds/books", headers=h).text)
        titles = [e.find("a:title", NS).text for e in books.findall("a:entry", NS)]
        assert titles == ["Apple Story", "Zebra Tales"]  # A to Z
        entry = books.find("a:entry", NS)
        acq = [l for l in entry.findall("a:link", NS) if l.get("rel").endswith("/acquisition")][0]
        assert acq.get("type") == "application/epub+zip"
        f = app.get(acq.get("href"), headers=h)
        assert f.status_code == 200 and f.content[:2] == b"PK"
        assert app.get(acq.get("href")).status_code == 401  # files need the login too
        cover = [l for l in entry.findall("a:link", NS) if l.get("rel").endswith("/image")][0]
        assert app.get(cover.get("href"), headers=h).status_code == 200
    finally:
        app.__exit__(None, None, None)


def test_opds_search_authors_and_paging(admin):
    upload(admin, "Zebra Tales", ("Ann Author",))
    upload(admin, "Apple Story", ("Bob Writer",))
    app = anon(admin)
    try:
        h = basic("boss", "adminpass1")
        found = ET.fromstring(app.get("/opds/books?q=zebra", headers=h).text)
        assert [e.find("a:title", NS).text for e in found.findall("a:entry", NS)] == ["Zebra Tales"]
        by_author = ET.fromstring(app.get("/opds/authors/Bob%20Writer", headers=h).text)
        assert [e.find("a:title", NS).text for e in by_author.findall("a:entry", NS)] == ["Apple Story"]
        names = [e.find("a:title", NS).text for e in ET.fromstring(app.get("/opds/authors", headers=h).text).findall("a:entry", NS)]
        assert names == ["Ann Author", "Bob Writer"]
        assert app.get("/opds/search.xml", headers=h).status_code == 200
        assert app.get("/opds/new", headers=h).status_code == 200
    finally:
        app.__exit__(None, None, None)


def test_opds_blocks_disabled_and_locks_out_guessers(admin, make_user):
    friend, user = make_user(username="friend", password="friendpass1")
    app = anon(admin)
    try:
        assert app.get("/opds", headers=basic("friend", "friendpass1")).status_code == 200
        admin.patch(f"{API}/users/{user['id']}", json={"disabled": True})
        assert app.get("/opds", headers=basic("friend", "friendpass1")).status_code == 401
        for _ in range(5):
            app.get("/opds", headers=basic("boss", "nope"))
        assert app.get("/opds", headers=basic("boss", "adminpass1")).status_code == 429
    finally:
        app.__exit__(None, None, None)
