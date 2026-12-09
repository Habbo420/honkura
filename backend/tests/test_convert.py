"""PDF -> EPUB conversion (built-in converter, and Calibre when installed)."""

import time
import zipfile

import pytest

from honkura.files.epub import read_epub
from honkura.files.pdf2epub import calibre_path

from . import samples
from .test_library import API, upload


def wait_for(client, job_id, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"{API}/jobs/{job_id}").json()
        if job["state"] in ("done", "failed"):
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def _pdf_book(client, name="Jo Teller - The Letter.pdf"):
    [res] = upload(client, (name, samples.story_pdf()))
    assert res["status"] == "imported", res
    return res["book_id"]


def test_builtin_conversion(admin, settings):
    book_id = _pdf_book(admin)
    r = admin.post(f"{API}/books/{book_id}/convert", json={"engine": "builtin"})
    assert r.status_code == 202, r.text
    job = wait_for(admin, r.json()["id"])
    assert job["state"] == "done", job
    assert job["progress"] == 100 and "built-in" in job["message"]

    book = admin.get(f"{API}/books/{book_id}").json()
    assert sorted(f["format"] for f in book["files"]) == ["epub", "pdf"]
    path = settings.data_dir / "books" / "Jo Teller" / "The Letter" / "The Letter.epub"
    info = read_epub(path)
    assert info.title == "The Letter" and info.authors == ["Jo Teller"]

    with zipfile.ZipFile(path) as zf:
        assert zf.namelist()[0] == "mimetype"
        text = "".join(zf.read(n).decode() for n in zf.namelist() if n.startswith("OEBPS/part"))
        nav = zf.read("OEBPS/nav.xhtml").decode()
    assert "<h2" in text and "Chapter One" in text and "Chapter Two" in nav
    assert "quiet morning in the small town" in text
    assert "My Book" not in text  # running header removed
    assert list((settings.data_dir / "tmp").glob("convert-*")) == []


def test_convert_refusals(admin):
    book_id = _pdf_book(admin)
    [epub] = upload(admin, ("x.epub", samples.epub()))
    assert admin.post(f"{API}/books/{epub['book_id']}/convert", json={}).json()["code"] == "no_pdf"
    assert admin.post(f"{API}/books/999/convert", json={}).status_code == 404
    job = wait_for(admin, admin.post(f"{API}/books/{book_id}/convert", json={"engine": "builtin"}).json()["id"])
    assert job["state"] == "done"
    r = admin.post(f"{API}/books/{book_id}/convert", json={})
    assert r.status_code == 409 and r.json()["code"] == "already_epub"


def test_scanned_pdf_fails_with_reason(admin):
    [res] = upload(admin, ("Scan.pdf", samples.PDF))  # no text in it
    job = wait_for(admin, admin.post(f"{API}/books/{res['book_id']}/convert", json={"engine": "builtin"}).json()["id"])
    assert job["state"] == "failed" and job["error"]


def test_convert_permission_and_job_privacy(admin, make_user):
    book_id = _pdf_book(admin)
    viewer, _ = make_user("viewer", can_download=False)
    assert viewer.post(f"{API}/books/{book_id}/convert", json={}).status_code == 403
    job = admin.post(f"{API}/books/{book_id}/convert", json={"engine": "builtin"}).json()
    assert viewer.get(f"{API}/jobs/{job['id']}").status_code == 404
    assert viewer.get(f"{API}/jobs").json()["total"] == 0
    wait_for(admin, job["id"])
    assert admin.get(f"{API}/jobs").json()["total"] == 1


def test_engines(admin):
    e = admin.get(f"{API}/convert/engines").json()
    assert e["builtin"] is True and e["calibre"] == (calibre_path() is not None)


@pytest.mark.skipif(calibre_path() is None, reason="Calibre not installed")
def test_calibre_conversion(admin):
    book_id = _pdf_book(admin)
    job = wait_for(admin, admin.post(f"{API}/books/{book_id}/convert", json={"engine": "calibre"}).json()["id"])
    assert job["state"] == "done", job
    assert "Calibre" in job["message"]
    epub = admin.get(f"{API}/books/{book_id}/file/epub")
    assert epub.status_code == 200 and epub.content[:2] == b"PK"


def _cover(client, book_id):
    url = client.get(f"{API}/books/{book_id}").json()["cover_url"]
    assert url, "book has no cover"
    r = client.get(url)
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    return url, r.content


def test_pdf_upload_uses_first_page_as_cover(admin):
    import io

    from PIL import Image
    book_id = _pdf_book(admin)
    _, data = _cover(admin, book_id)
    with Image.open(io.BytesIO(data)) as img:
        w, h = img.size
        assert h > w  # a portrait page, drawn from the PDF
        assert img.convert("L").getextrema()[1] > 200  # mostly white paper, not a blank


def test_broken_pdf_still_uploads_without_cover(admin):
    [res] = upload(admin, ("Broken.pdf", b"%PDF-1.4\nnot really a pdf"))
    assert res["status"] == "imported", res
    assert admin.get(f"{API}/books/{res['book_id']}").json()["cover_url"] is None


@pytest.mark.skipif(calibre_path() is None, reason="Calibre not installed")
def test_calibre_keeps_first_page_cover(admin):
    book_id = _pdf_book(admin)
    before = _cover(admin, book_id)
    job = wait_for(admin, admin.post(f"{API}/books/{book_id}/convert", json={"engine": "calibre"}).json()["id"])
    assert job["state"] == "done", job
    assert _cover(admin, book_id) == before  # not replaced by Calibre's title card


def test_pdf_covers_command(admin, settings, monkeypatch):
    from honkura import cli, config
    from honkura.db import Database
    from honkura.models import Book

    book_id = _pdf_book(admin)
    db = Database(settings)
    with db.SessionLocal() as s:  # like a PDF uploaded before covers were drawn
        s.get(Book, book_id).cover_path = None
        s.commit()
    assert admin.get(f"{API}/books/{book_id}").json()["cover_url"] is None

    monkeypatch.setattr(config, "get_settings", lambda: settings)
    assert cli.main(["pdf-covers"]) == 0
    _cover(admin, book_id)
