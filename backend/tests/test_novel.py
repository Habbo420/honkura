"""Novel plugins: install from a plugin list, browse, read online, download, sanitise (needs Node.js)."""

import json
import shutil
import time

import httpx
import pytest

from honkura.files.novelhtml import clean_html

from .test_library import API

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")

REPO = "https://plugins.example.com/list.json"
PLUGIN_URL = "https://plugins.example.com/fake.js"
PLUGIN = """
exports.default = { id: "fake", name: "Fake Novels", site: "https://fake.example", version: "1.0.0",
  popularNovels: async (page, o) => page > 1 ? [] : [{ name: o.showLatestNovels ? "Latest Tale" : "Popular Tale", path: "/n/1", cover: "" }],
  searchNovels: async (q) => [{ name: "Found " + q, path: "/n/1", cover: "" }],
  parseNovel: async (path) => ({ path, name: "Popular Tale", author: "A. Writer", genres: "Fantasy,Action",
    summary: "A tale.", status: "Ongoing", chapters: [
      { name: "Start", path: "/n/1/c1", chapterNumber: 1 }, { name: "Next", path: "/n/1/c2" }, { name: "Again", path: "/n/1/c2b", chapterNumber: 2 }] }),
  parseChapter: async (path) => "<p>Hello <b>reader</b></p><script>alert(1)</script><img src=x onerror=alert(2)><p onclick='x()'>Bye</p>" };
"""


@pytest.fixture
def novel(admin, monkeypatch):
    def handler(request: httpx.Request):
        if str(request.url) == REPO:
            return httpx.Response(200, json=[{"id": "fake", "name": "Fake Novels", "site": "https://fake.example",
                                              "lang": "English", "version": "1.0.0", "url": PLUGIN_URL}])
        if str(request.url) == PLUGIN_URL:
            return httpx.Response(200, text=PLUGIN)
        return httpx.Response(404)
    admin.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("honkura.api.novel_plugins.public_url", lambda url: True)
    assert admin.get(f"{API}/novel/status").json()["available"] is True
    assert admin.post(f"{API}/novel/repos", json={"url": REPO}).status_code == 201
    r = admin.post(f"{API}/novel/plugins/fake/install")
    assert r.status_code == 200, r.text
    return r.json()["source_id"]


def wait_jobs(client, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        jobs = client.get(f"{API}/jobs?kind=download&page_size=200").json()["items"]
        if jobs and all(j["state"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.1)
    raise AssertionError(f"jobs did not finish: {jobs}")


def test_install_browse_read_and_download(admin, novel, settings):
    plugins = admin.get(f"{API}/novel/plugins").json()
    assert plugins[0]["installed"] and plugins[0]["source_id"] == novel and not plugins[0]["update_available"]
    assert (settings.data_dir / "config/plugins/novel/fake.js").is_file()

    pop = admin.get(f"{API}/sources/{novel}/popular").json()
    assert [s["title"] for s in pop["items"]] == ["Popular Tale"]
    assert admin.get(f"{API}/sources/{novel}/popular?page=2").json()["items"] == []
    assert admin.get(f"{API}/sources/{novel}/latest").json()["items"][0]["title"] == "Latest Tale"
    assert admin.get(f"{API}/sources/{novel}/search?q=zed").json()["items"][0]["title"] == "Found zed"

    # Read online first: the series exists but nothing is downloaded and it is not in the library.
    r = admin.post(f"{API}/sources/{novel}/read", json={"remote_id": "/n/1", "chapter_remote_id": "/n/1/c1"})
    assert r.status_code == 200, r.text
    series_id = r.json()["series_id"]
    series = admin.get(f"{API}/series/{series_id}").json()
    assert series["media"] == "novel" and series["author"] == "A. Writer" and series["tags"] == ["Fantasy", "Action"]
    assert series["status"] == "ongoing" and not series["in_library"]
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert [c["number"] for c in chapters] == [1.0, 2.0, 3.0] or len({c["number"] for c in chapters}) == 3
    first = chapters[0]["id"]
    text = admin.get(f"{API}/chapters/{first}/text")
    assert text.status_code == 200 and text.text == "<p>Hello <b>reader</b></p><p>Bye</p>"
    assert admin.get(f"{API}/chapters/{first}").json()["media"] == "novel"

    # Download it: the same text comes from the server's own file.
    r = admin.post(f"{API}/downloads", json={"series_id": series_id, "chapter_ids": [first]})
    assert r.status_code == 202, r.text
    assert [j["state"] for j in wait_jobs(admin)] == ["done"]
    assert admin.get(f"{API}/series/{series_id}/chapters").json()[0]["downloaded"]
    assert len(list((settings.data_dir / "novels/Popular Tale").glob("c*.html"))) == 1
    assert admin.get(f"{API}/chapters/{first}/text").text == text.text
    assert admin.get(f"{API}/chapters/{first}/pages").status_code == 409

    # Uninstall: the source is turned off, the downloaded chapter still reads.
    assert admin.post(f"{API}/novel/plugins/fake/uninstall").status_code == 204
    assert not (settings.data_dir / "config/plugins/novel/fake.js").exists()
    assert admin.get(f"{API}/chapters/{first}/text").status_code == 200


def test_only_admin_and_bad_inputs(admin, make_user, novel):
    friend, _ = make_user()
    assert friend.get(f"{API}/novel/plugins").status_code == 403
    assert admin.post(f"{API}/novel/repos", json={"url": "http://plain.example/x.json"}).status_code == 422
    assert admin.post(f"{API}/novel/plugins/nope/install").status_code == 404


def test_sanitiser():
    assert clean_html("<div><script>x()</script><p style='a'>Hi</p><iframe src=x>no</iframe></div>") == "<div><p>Hi</p></div>"
    assert clean_html('<a href="javascript:alert(1)">x</a>') == "<a>x</a>"
    assert 'rel="noreferrer noopener"' in clean_html('<a href="https://a.example/?q=1&b=2">x</a>')
    assert clean_html("one\ntwo") == "<p>one</p><p>two</p>"
    assert clean_html("<p>unclosed <b>bold") == "<p>unclosed <b>bold</b></p>"
    assert clean_html("<script>only()</script>") == ""
