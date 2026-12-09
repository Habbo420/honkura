"""Phase 1.3 and 1.4: upload and import, library, series and book pages, reading, progress, folders."""

import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from . import samples

API = "/api/v1"


def upload(client, *files, **form):
    payload = [("files", (name, data, "application/octet-stream")) for name, data in files]
    r = client.post(f"{API}/uploads", files=payload, data=form)
    assert r.status_code == 200, r.text
    return r.json()["results"]


# ---------- import ----------

def test_upload_cbz_creates_series_and_chapter(admin, settings):
    [res] = upload(admin, ("Moon Story - Chapter 2.cbz", samples.cbz(3)))
    assert res["status"] == "imported" and res["kind"] == "series", res
    series = admin.get(f"{API}/series/{res['series_id']}").json()
    assert series["title"] == "Moon Story" and series["chapter_count"] == 1 and series["in_library"]
    assert series["cover_url"]

    # File layout: data/manga/Moon Story/c002.cbz + cover.jpg, pages renamed, junk dropped, ComicInfo added.
    folder = settings.data_dir / "manga" / "Moon Story"
    assert (folder / "cover.jpg").is_file()
    with zipfile.ZipFile(folder / "c002.cbz") as zf:
        assert zf.namelist() == ["001.png", "002.png", "003.png", "ComicInfo.xml"]
        assert b"<Number>2</Number>" in zf.read("ComicInfo.xml")
    assert list((settings.data_dir / "tmp").glob("*.part")) == []


def test_comicinfo_wins_over_filename(admin):
    info = """<ComicInfo><Series>Real Name</Series><Number>7.5</Number><Title>Night</Title>
    <Writer>Kei Author</Writer><Genre>Action, Drama</Genre><LanguageISO>EN</LanguageISO></ComicInfo>"""
    [res] = upload(admin, ("whatever.cbz", samples.cbz(2, comicinfo=info)))
    s = admin.get(f"{API}/series/{res['series_id']}").json()
    assert s["title"] == "Real Name" and s["author"] == "Kei Author" and s["tags"] == ["Action", "Drama"]
    [ch] = admin.get(f"{API}/series/{res['series_id']}/chapters").json()
    assert ch["number"] == 7.5 and ch["title"] == "Night" and ch["language"] == "en" and ch["page_count"] == 2


def test_chapters_join_same_series_and_duplicates_detected(admin):
    upload(admin, ("Sun Saga c1.cbz", samples.cbz()), ("Sun Saga c2.cbz", samples.cbz()))
    [dup] = upload(admin, ("Sun Saga c2.cbz", samples.cbz()))
    assert dup["status"] == "duplicate"
    lib = admin.get(f"{API}/library").json()
    assert lib["total"] == 1 and lib["items"][0]["chapter_count"] == 2


def test_series_override(admin):
    [a] = upload(admin, ("random 1.cbz", samples.cbz()), series_title="Chosen Name")
    [b] = upload(admin, ("other.cbz", samples.cbz()), series_id=str(a["series_id"]))
    assert a["series_id"] == b["series_id"]
    numbers = [c["number"] for c in admin.get(f"{API}/series/{a['series_id']}/chapters").json()]
    assert numbers == [1.0, 2.0]  # no number in the name: next free number


def test_zip_disguised_as_cbr(admin):
    [res] = upload(admin, ("Rar Tale c1.cbr", samples.cbz()))
    assert res["status"] == "imported"


def test_bad_files_fail_with_reason(admin):
    results = upload(admin,
                     ("broken.cbz", b"not a zip"),
                     ("empty.cbz", samples.cbz(names=["a.txt"], junk=False)),
                     ("book.epub", b"nope"),
                     ("fake.pdf", b"hello"),
                     ("song.mp3", b"x"))
    assert [r["status"] for r in results] == ["failed"] * 5
    assert all(r["message"] for r in results)
    assert admin.get(f"{API}/library").json()["total"] == 0


def test_fake_image_pages_skipped(admin):
    data = samples.cbz(names=["p1.png", "p2.png"], junk=False)
    import io
    buf = io.BytesIO(data)
    with zipfile.ZipFile(buf, "a") as zf:
        zf.writestr("p3.jpg", b"this is not an image")
    [res] = upload(admin, ("Skip c1.cbz", buf.getvalue()))
    assert res["status"] == "imported" and "2 pages" in res["message"]


def test_upload_epub(admin, settings):
    [res] = upload(admin, ("x.epub", samples.epub(series="Quiet Series", series_index=2)))
    assert res["status"] == "imported" and res["kind"] == "book", res
    book = admin.get(f"{API}/books/{res['book_id']}").json()
    assert book["title"] == "A Quiet Book" and book["authors"] == ["Ada Writer"]
    assert book["language"] == "en" and book["isbn"] == "9780306406157" and book["publisher"] == "Small Press"
    assert book["summary"] == "A short summary."
    assert book["series_name"] == "Quiet Series" and book["series_index"] == 2
    assert book["tags"] == ["Fiction"] and book["cover_url"]
    assert [f["format"] for f in book["files"]] == ["epub"]
    assert (settings.data_dir / "books" / "Ada Writer" / "A Quiet Book" / "A Quiet Book.epub").is_file()
    assert (settings.data_dir / "books" / "Ada Writer" / "A Quiet Book" / "cover.jpg").is_file()

    cover = admin.get(book["cover_url"])
    assert cover.status_code == 200 and cover.headers["content-type"] == "image/jpeg"


def test_pdf_joins_matching_book_and_duplicates(admin):
    [e] = upload(admin, ("x.epub", samples.epub(title="Twin", authors=("Bo Smith",))))
    [p] = upload(admin, ("Bo Smith - Twin.pdf", samples.PDF))
    assert p["status"] == "imported" and p["book_id"] == e["book_id"]
    book = admin.get(f"{API}/books/{e['book_id']}").json()
    assert sorted(f["format"] for f in book["files"]) == ["epub", "pdf"]
    [dup] = upload(admin, ("again.epub", samples.epub(title="Twin", authors=("Bo Smith",))))
    assert dup["status"] == "duplicate"


def test_pdf_without_metadata(admin):
    [p] = upload(admin, ("Some Manual.pdf", samples.PDF))
    book = admin.get(f"{API}/books/{p['book_id']}").json()
    assert book["title"] == "Some Manual" and book["authors"] == [] and book["cover_url"] is None


def test_book_file_supports_range(admin):
    [res] = upload(admin, ("x.epub", samples.epub()))
    url = f"{API}/books/{res['book_id']}/file/epub"
    full = admin.get(url)
    assert full.status_code == 200 and full.headers["content-type"] == "application/epub+zip"
    part = admin.get(url, headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == full.content[:10]


def test_upload_needs_login(client):
    r = client.post(f"{API}/uploads", files=[("files", ("a.cbz", b"x"))])
    assert r.status_code == 401


def test_upload_size_limit(admin, settings):
    settings.max_upload_mb = 0
    [res] = upload(admin, ("Big c1.cbz", samples.cbz()))
    assert res["status"] == "failed" and "limit" in res["message"]


# ---------- reading pages ----------

def test_pages_served_from_cbz(admin):
    [res] = upload(admin, ("Read Me c1.cbz", samples.cbz(3)))
    pages = admin.get(f"{API}/chapters/{res['chapter_id']}/pages").json()
    assert pages["count"] == 3
    img = admin.get(pages["urls"][0])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert img.content.startswith(b"\x89PNG") and "max-age" in img.headers["cache-control"]
    assert admin.get(f"{API}/chapters/{res['chapter_id']}/pages/4").status_code == 404
    assert admin.get(f"{API}/chapters/{res['chapter_id']}/pages/0").status_code == 404


def test_chapter_prev_next(admin):
    ids = [r["chapter_id"] for r in upload(admin, *[(f"Nav c{n}.cbz", samples.cbz(1)) for n in (1, 2, 3)])]
    mid = admin.get(f"{API}/chapters/{ids[1]}").json()
    assert mid["prev_id"] == ids[0] and mid["next_id"] == ids[2] and mid["series_title"] == "Nav"
    assert admin.get(f"{API}/chapters/{ids[2]}").json()["next_id"] is None


def test_pages_need_login(admin):
    [res] = upload(admin, ("Lock c1.cbz", samples.cbz(1)))
    anon = TestClient(admin.app)
    assert anon.get(f"{API}/chapters/{res['chapter_id']}/pages/1").status_code == 401


# ---------- read marks and unread badges ----------

def test_read_marks_and_unread_counts(admin, make_user):
    ids = [r["chapter_id"] for r in upload(admin, *[(f"Badge c{n}.cbz", samples.cbz(1)) for n in (1, 2, 3)])]
    item = admin.get(f"{API}/library").json()["items"][0]
    assert item["unread_count"] == 3
    assert admin.post(f"{API}/chapters/read", json={"chapter_ids": ids[:2]}).status_code == 204
    admin.post(f"{API}/chapters/read", json={"chapter_ids": ids[:2]})  # twice is fine
    assert admin.get(f"{API}/library").json()["items"][0]["unread_count"] == 1
    chapters = admin.get(f"{API}/series/{item['id']}/chapters").json()
    assert [c["read"] for c in chapters] == [True, True, False]
    admin.post(f"{API}/chapters/read", json={"chapter_ids": [ids[0]], "read": False})
    assert admin.get(f"{API}/library").json()["items"][0]["unread_count"] == 2
    assert admin.get(f"{API}/library?unread=false").json()["total"] == 0

    # Read marks are per user.
    friend, _ = make_user()
    friend.post(f"{API}/library", json={"series_id": item["id"]})
    assert friend.get(f"{API}/library").json()["items"][0]["unread_count"] == 3


# ---------- library list, filters, facets ----------

def _fill(admin):
    upload(admin,
           ("x.epub", samples.epub(title="Banana Days", authors=("Cy Author",), subjects=("Comedy",), language="en")),
           ("y.epub", samples.epub(title="apple tales", authors=("Ada Writer",), subjects=("Fiction", "Drama"),
                                   language="fr", series="Fruit", series_index=1)),
           ("Cherry Comic c1.cbz", samples.cbz(1)))


def test_library_sort_and_kind(admin):
    _fill(admin)
    titles = [i["title"] for i in admin.get(f"{API}/library").json()["items"]]
    assert titles == ["apple tales", "Banana Days", "Cherry Comic"]  # case-insensitive
    desc = [i["title"] for i in admin.get(f"{API}/library?order=desc").json()["items"]]
    assert desc == titles[::-1]
    assert admin.get(f"{API}/library?kind=book").json()["total"] == 2
    assert admin.get(f"{API}/library?kind=series").json()["total"] == 1
    recent = admin.get(f"{API}/library?sort=recently_added").json()["items"]
    assert recent[0]["title"] == "Cherry Comic"  # uploaded last


def test_library_search_and_filters(admin):
    _fill(admin)

    def titles(query):
        return [i["title"] for i in admin.get(f"{API}/library?{query}").json()["items"]]

    assert titles("q=banana") == ["Banana Days"]
    assert titles("q=ada") == ["apple tales"]  # author
    assert titles("q=drama") == ["apple tales"]  # tag
    assert titles("q=apple%20fiction") == ["apple tales"]  # all words must match
    assert titles("author=cy%20author") == ["Banana Days"]
    assert titles("tag=Comedy") == ["Banana Days"]
    assert titles("series=Fruit") == ["apple tales"]
    assert titles("format=cbz") == ["Cherry Comic"]
    assert titles("language=fr") == ["apple tales"]


def test_library_paging(admin):
    upload(admin, *[(f"Page Test {n} c1.cbz", samples.cbz(1)) for n in range(5)])
    r = admin.get(f"{API}/library?page=2&page_size=2").json()
    assert r["total"] == 5 and r["page"] == 2 and len(r["items"]) == 2


def test_facets(admin):
    _fill(admin)
    f = admin.get(f"{API}/library/facets").json()
    assert {"value": "Ada Writer", "count": 1} in f["authors"]
    assert {"value": "Fiction", "count": 1} in f["tags"]
    assert {"value": "Fruit", "count": 1} in f["series"]
    assert {v["value"] for v in f["formats"]} == {"epub", "cbz"}
    assert {v["value"] for v in f["languages"]} == {"en", "fr"}
    assert f["publishers"] == [{"value": "Small Press", "count": 2}]


def test_private_library_shared_catalogue(admin, make_user):
    _fill(admin)
    friend, _ = make_user()
    assert friend.get(f"{API}/library").json()["total"] == 0  # own library starts empty
    everything = friend.get(f"{API}/library?scope=all").json()
    assert everything["total"] == 3 and not any(i["in_library"] for i in everything["items"])
    book_id = next(i["id"] for i in everything["items"] if i["kind"] == "book")
    assert friend.post(f"{API}/library", json={"book_id": book_id}).status_code == 201
    assert friend.post(f"{API}/library", json={"book_id": book_id}).status_code == 200
    assert friend.get(f"{API}/library").json()["total"] == 1
    assert friend.delete(f"{API}/library/books/{book_id}").status_code == 204
    assert friend.delete(f"{API}/library/books/{book_id}").status_code == 404
    assert friend.get(f"{API}/books/{book_id}").status_code == 200  # still on the server
    assert admin.get(f"{API}/library").json()["total"] == 3  # admin's library untouched


def test_item_ref_validation(admin):
    assert admin.post(f"{API}/library", json={}).status_code == 422
    assert admin.post(f"{API}/library", json={"series_id": 1, "book_id": 1}).status_code == 422
    assert admin.post(f"{API}/library", json={"series_id": 999}).status_code == 404


# ---------- metadata edit and delete (admin) ----------

def test_edit_metadata_admin_only(admin, make_user):
    [res] = upload(admin, ("x.epub", samples.epub()))
    friend, _ = make_user()
    url = f"{API}/books/{res['book_id']}"
    assert friend.patch(url, json={"title": "Hacked"}).status_code == 403
    r = admin.patch(url, json={"title": "Better Title", "tags": ["A", "B"], "rating": 8})
    assert r.status_code == 200 and r.json()["title"] == "Better Title" and r.json()["rating"] == 8


def test_delete_series_removes_files(admin, settings, make_user):
    [res] = upload(admin, ("Gone c1.cbz", samples.cbz(1)))
    friend, _ = make_user()
    assert friend.delete(f"{API}/series/{res['series_id']}").status_code == 403
    assert admin.delete(f"{API}/series/{res['series_id']}").status_code == 204
    assert not (settings.data_dir / "manga" / "Gone").exists()
    assert admin.get(f"{API}/library").json()["total"] == 0


def test_delete_book_removes_files(admin, settings):
    [res] = upload(admin, ("x.epub", samples.epub(title="Bye", authors=("Solo",))))
    assert admin.delete(f"{API}/books/{res['book_id']}").status_code == 204
    assert not (settings.data_dir / "books" / "Solo").exists()


# ---------- progress (R4) ----------

def test_book_progress_resumes_on_other_device(admin):
    [res] = upload(admin, ("x.epub", samples.epub()))
    url = f"{API}/progress/books/{res['book_id']}"
    assert admin.get(url).json() == {"latest": None, "devices": []}
    admin.put(url, json={"device": "laptop", "cfi": "epubcfi(/6/4!/4/2)", "percent": 10})
    phone = admin.put(url, json={"device": "phone", "cfi": "epubcfi(/6/8!/4/2)", "percent": 40}).json()
    assert phone["latest"]["device"] == "phone" and len(phone["devices"]) == 2
    assert admin.get(url).json()["latest"]["percent"] == 40
    assert admin.get(f"{API}/library").json()["items"][0]["progress_percent"] == 40


def test_stale_progress_ignored(admin):
    [res] = upload(admin, ("x.epub", samples.epub()))
    url = f"{API}/progress/books/{res['book_id']}"
    now = datetime.now(timezone.utc)
    admin.put(url, json={"device": "phone", "percent": 50, "updated_at": now.isoformat()})
    old = (now - timedelta(hours=1)).isoformat()
    state = admin.put(url, json={"device": "phone", "percent": 5, "updated_at": old}).json()
    assert state["latest"]["percent"] == 50


def test_manga_progress(admin):
    [a, b] = upload(admin, ("Prog c1.cbz", samples.cbz(3)), ("Prog c2.cbz", samples.cbz(3)))
    url = f"{API}/progress/series/{a['series_id']}"
    assert admin.put(url, json={"device": "tab", "page": 2}).status_code == 422  # needs a chapter
    state = admin.put(url, json={"device": "tab", "chapter_id": b["chapter_id"], "page": 2}).json()
    assert state["latest"]["chapter_id"] == b["chapter_id"] and state["latest"]["page"] == 2
    chapters = admin.get(f"{API}/series/{a['series_id']}/chapters").json()
    assert [c["last_page"] for c in chapters] == [None, 2]
    assert admin.get(f"{API}/library").json()["items"][0]["last_read_at"]

    [other] = upload(admin, ("Other c1.cbz", samples.cbz(1)))
    r = admin.put(url, json={"device": "tab", "chapter_id": other["chapter_id"], "page": 1})
    assert r.status_code == 422  # chapter from another series


def test_progress_is_per_user(admin, make_user):
    [res] = upload(admin, ("x.epub", samples.epub()))
    url = f"{API}/progress/books/{res['book_id']}"
    admin.put(url, json={"device": "a", "percent": 70})
    friend, _ = make_user()
    assert friend.get(url).json()["latest"] is None


# ---------- folders (L9, L10) ----------

def test_folders_nest_and_filter(admin):
    _fill(admin)
    items = admin.get(f"{API}/library").json()["items"]
    top = admin.post(f"{API}/folders", json={"name": "Favourites"}).json()
    sub = admin.post(f"{API}/folders", json={"name": "Deep", "parent_id": top["id"]}).json()
    deeper = admin.post(f"{API}/folders", json={"name": "Deeper", "parent_id": sub["id"]}).json()
    assert deeper["parent_id"] == sub["id"]

    book = next(i for i in items if i["kind"] == "book")
    comic = next(i for i in items if i["kind"] == "series")
    r = admin.put(f"{API}/folders/{top['id']}/items", json={"add": [{"book_id": book["id"]}, {"series_id": comic["id"]}]})
    assert r.json()["item_count"] == 2
    admin.put(f"{API}/folders/{top['id']}/items", json={"add": [{"book_id": book["id"]}]})  # again: no change
    admin.put(f"{API}/folders/{sub['id']}/items", json={"add": [{"book_id": book["id"]}]})  # several folders

    in_top = admin.get(f"{API}/library?folder_id={top['id']}").json()
    assert in_top["total"] == 2
    admin.put(f"{API}/folders/{top['id']}/items", json={"remove": [{"series_id": comic["id"]}]})
    assert admin.get(f"{API}/library?folder_id={top['id']}").json()["total"] == 1

    # Deleting a folder deletes its subfolders, never the items.
    assert admin.delete(f"{API}/folders/{top['id']}").status_code == 204
    assert admin.get(f"{API}/folders").json() == []
    assert admin.get(f"{API}/library").json()["total"] == 3


def test_folder_move_and_cycle(admin):
    a = admin.post(f"{API}/folders", json={"name": "A"}).json()
    b = admin.post(f"{API}/folders", json={"name": "B", "parent_id": a["id"]}).json()
    r = admin.patch(f"{API}/folders/{a['id']}", json={"parent_id": b["id"]})
    assert r.status_code == 409 and r.json()["code"] == "folder_cycle"
    assert admin.patch(f"{API}/folders/{a['id']}", json={"parent_id": a["id"]}).status_code == 409
    moved = admin.patch(f"{API}/folders/{b['id']}", json={"parent_id": None, "name": "B2"}).json()
    assert moved["parent_id"] is None and moved["name"] == "B2"


def test_folders_are_private(admin, make_user):
    mine = admin.post(f"{API}/folders", json={"name": "Mine"}).json()
    friend, _ = make_user()
    assert friend.get(f"{API}/folders").json() == []
    assert friend.delete(f"{API}/folders/{mine['id']}").status_code == 404
    assert friend.get(f"{API}/library?folder_id={mine['id']}").status_code == 404
    assert friend.post(f"{API}/folders", json={"name": "x", "parent_id": mine["id"]}).status_code == 404


def test_deleting_user_keeps_files(admin, make_user, settings):
    friend, info = make_user()
    upload(friend, ("Kept c1.cbz", samples.cbz(1)))
    admin.delete(f"{API}/users/{info['id']}")
    assert (settings.data_dir / "manga" / "Kept" / "c001.cbz").is_file()
    con = sqlite3.connect(settings.db_path)
    assert con.execute("SELECT count(*) FROM library_entry").fetchone()[0] == 0


def test_titles_list(admin):
    upload(admin, ("Zed Author - Zebra.epub", samples.epub(title="Zebra", authors=("Zed Author",))),
           ("Apple Tale v01 c001.cbz", samples.cbz(2)))
    titles = admin.get(f"{API}/library/titles").json()
    assert [t["title"] for t in titles] == ["Apple Tale", "Zebra"]
    assert [t["kind"] for t in titles] == ["series", "book"]
    assert [t["title"] for t in admin.get(f"{API}/library/titles?kind=book").json()] == ["Zebra"]
