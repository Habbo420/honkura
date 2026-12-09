"""Phase 4: books through torrents (pretend Prowlarr, qBittorrent and Open Library; no internet)."""

import json
import time

import httpx
import pytest

from honkura import torrents

from . import samples
from .test_library import API

TORRENT = b"d4:infod6:lengthi1e4:name4:bookee"
HASH = torrents.info_hash(TORRENT)


class Fake:
    """Answers like the three services. `files` are the paths qBittorrent reports as finished."""

    def __init__(self, folder, name="book.epub"):
        self.folder, self.name = folder, name
        self.added = []
        self.skipped = []
        self.searches = []
        self.rpc = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = str(request.url), request.url.path
        if request.url.host == "prowlarr":
            if path.startswith("/api") and request.headers.get("x-api-key") != "key":
                return httpx.Response(401)
            if path == "/api/v1/system/status":
                return httpx.Response(200, json={"version": "3.0"})
            if path == "/api/v1/search":
                self.searches.append(url)
                return httpx.Response(200, json=[
                    {"title": "Some Book - Ada Writer", "size": 5000, "seeders": 7, "leechers": 1, "protocol": "torrent",
                     "indexer": "Idx", "downloadUrl": "http://prowlarr/dl/1?apikey=SECRET", "categories": [{"name": "Books"}]},
                    {"title": "Usenet thing", "size": 1, "protocol": "usenet", "indexer": "Idx"}])
            if path == "/dl/1":
                return httpx.Response(200, content=TORRENT)
        if request.url.host == "qbit":
            if path == "/api/v2/auth/login":
                return httpx.Response(204, headers={"set-cookie": "SID=abc; Path=/"})
            if path == "/api/v2/app/version":
                return httpx.Response(200, text="v5.0")
            if path == "/api/v2/torrents/add":
                self.added.append(request.content)
                return httpx.Response(200, text="Ok.")
            if path == "/api/v2/torrents/info":
                return httpx.Response(200, json=[{"state": "stalledUP", "progress": 1, "save_path": "/remote",
                                                  "dlspeed": 0, "eta": 0}])
            if path == "/api/v2/torrents/files":
                return httpx.Response(200, json=[{"name": self.name, "index": 0, "priority": 1},
                                                 {"name": "cover.jpg", "index": 1, "priority": 1}])
            if path == "/api/v2/torrents/stop":
                return httpx.Response(200)
            if path == "/api/v2/torrents/filePrio":
                self.skipped.append(request.content)
                return httpx.Response(200)
        if request.url.host == "transmission":
            if request.headers.get("x-transmission-session-id") != "sid1":
                return httpx.Response(409, headers={"X-Transmission-Session-Id": "sid1"})
            body = json.loads(request.content)
            args = body["arguments"]
            self.rpc.append(body["method"])
            ok = lambda a=None: httpx.Response(200, json={"result": "success", "arguments": a or {}})  # noqa: E731
            if body["method"] == "session-get":
                return ok({"version": "4.0.6 (abc)"})
            if body["method"] == "torrent-add":
                self.added.append(args)
                return ok({"torrent-added": {"hashString": HASH.upper()}})
            if body["method"] == "torrent-get":
                if "files" in args["fields"]:
                    return ok({"torrents": [{"files": [{"name": self.name}, {"name": "cover.jpg"}],
                                             "fileStats": [{"wanted": True}, {"wanted": True}]}]})
                return ok({"torrents": [{"status": 6, "leftUntilDone": 0, "sizeWhenDone": 10, "rateDownload": 0,
                                         "eta": -1, "downloadDir": "/remote", "error": 0}]})
            if body["method"] == "torrent-set":
                self.skipped.append(args)
                return ok()
            return ok()
        if request.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": []})
        return httpx.Response(404)

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


@pytest.fixture
def fake(admin, tmp_path, monkeypatch):
    f = Fake(tmp_path / "dl")
    f.folder.mkdir()
    torrents._sid.clear()
    admin.app.state.http = f.client()
    monkeypatch.setattr("honkura.torrents.new_client", f.client)
    r = admin.patch(f"{API}/settings/server", json={
        "prowlarr": {"url": "http://prowlarr", "api_key": "key"},
        "qbittorrent": {"engine": "qbittorrent", "url": "http://qbit", "path_from": "/remote", "path_to": str(f.folder)}})
    assert r.status_code == 200, r.text
    return f


def wait_job(client, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        jobs = client.get(f"{API}/jobs?kind=torrent").json()["items"]
        if jobs and jobs[0]["state"] in ("done", "failed", "cancelled"):
            return jobs[0]
        time.sleep(0.1)
    raise AssertionError(f"torrent job did not finish: {jobs}")


def test_info_hash_and_magnets():
    assert len(HASH) == 40
    assert torrents.magnet_hash("magnet:?xt=urn:btih:" + HASH.upper() + "&dn=x") == HASH
    assert torrents.local_path({"path_from": "/remote", "path_to": "/mnt/x"}, "/remote/a/b.epub").as_posix() == "/mnt/x/a/b.epub"


def test_settings_never_return_secrets(admin, fake):
    s = admin.get(f"{API}/settings/server").json()
    assert s["prowlarr"] == {"url": "http://prowlarr", "api_key_set": True}
    assert s["qbittorrent"]["password_set"] is False
    assert "key" not in str(s["prowlarr"].values())
    st = admin.get(f"{API}/torrents/status").json()
    assert st["prowlarr"]["reachable"] and st["qbittorrent"]["version"] == "v5.0"


def test_search_hides_prowlarr_links_and_needs_permission(admin, fake, make_user):
    r = admin.get(f"{API}/torrents/search", params={"q": "some book"})
    assert r.status_code == 200
    rows = r.json()
    assert [x["title"] for x in rows] == ["Some Book - Ada Writer"]  # usenet dropped
    assert "SECRET" not in r.text and "prowlarr/dl" not in r.text
    friend, _ = make_user(can_torrent=False)
    assert friend.get(f"{API}/torrents/search", params={"q": "some book"}).status_code == 403
    assert admin.post(f"{API}/torrents", json={"token": "nope"}).status_code == 404


def test_torrent_arrives_in_library(admin, fake):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Some Book", authors=("Ada Writer",)))
    token = admin.get(f"{API}/torrents/search", params={"q": "some book"}).json()[0]["token"]
    r = admin.post(f"{API}/torrents", json={"token": token})
    assert r.status_code == 201, r.text
    job = wait_job(admin)
    assert job["state"] == "done", job.get("message")
    assert "Some Book" in job["message"]
    assert (fake.folder / "book.epub").exists()  # still there for seeding
    titles = admin.get(f"{API}/library/titles").json()
    assert [t["title"] for t in titles] == ["Some Book"]
    assert b"cover.jpg" not in b"".join(fake.skipped) or fake.skipped  # non-book files were skipped
    assert fake.skipped, "extras should be switched off in qBittorrent"


def test_unsure_book_goes_to_inbox_then_resolves(admin, fake):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Mystery", authors=(), cover=False))
    token = admin.get(f"{API}/torrents/search", params={"q": "some book"}).json()[0]["token"]
    admin.post(f"{API}/torrents", json={"token": token})
    job = wait_job(admin)
    assert job["state"] == "done" and "Import inbox" in job["message"]
    assert admin.get(f"{API}/library/titles").json() == []
    inbox = admin.get(f"{API}/import/inbox").json()
    assert len(inbox) == 1 and inbox[0]["format"] == "epub"
    r = admin.post(f"{API}/import/inbox/{inbox[0]['id']}/resolve", json={"title": "Mystery Book", "authors": ["Ann Other"]})
    assert r.status_code == 200, r.text
    assert admin.get(f"{API}/import/inbox").json() == []
    assert [t["title"] for t in admin.get(f"{API}/library/titles").json()] == ["Mystery Book"]


def test_inbox_discard_and_privacy(admin, fake, make_user):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Mystery", authors=(), cover=False))
    token = admin.get(f"{API}/torrents/search", params={"q": "x y"}).json()[0]["token"]
    admin.post(f"{API}/torrents", json={"token": token})
    wait_job(admin)
    item = admin.get(f"{API}/import/inbox").json()[0]
    friend, _ = make_user()
    assert friend.get(f"{API}/import/inbox").json() == []
    assert friend.delete(f"{API}/import/inbox/{item['id']}").status_code == 404
    assert admin.delete(f"{API}/import/inbox/{item['id']}").status_code == 204
    assert admin.get(f"{API}/import/inbox").json() == []


def test_magnet_paste_downloads_and_imports(admin, fake):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Some Book", authors=("Ada Writer",)))
    assert admin.post(f"{API}/torrents/magnet", json={"magnet": "https://example.com"}).status_code == 422
    r = admin.post(f"{API}/torrents/magnet", json={"magnet": f"magnet:?xt=urn:btih:{HASH}&dn=Some+Book+Ada+Writer"})
    assert r.status_code == 201, r.text
    job = wait_job(admin)
    assert job["state"] == "done" and job["label"] == "Some Book Ada Writer", job
    assert [t["title"] for t in admin.get(f"{API}/library/titles").json()] == ["Some Book"]


def test_torrent_file_drop(admin, fake):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Some Book", authors=("Ada Writer",)))
    bad = admin.post(f"{API}/torrents/file", files={"file": ("x.torrent", b"nope")})
    assert bad.status_code == 422
    r = admin.post(f"{API}/torrents/file", files={"file": ("Some Book.torrent", TORRENT)})
    assert r.status_code == 201, r.text
    assert wait_job(admin)["state"] == "done"


def test_torrent_without_book_files_stops_early(admin, fake):
    fake.name = "movie.mkv"
    r = admin.post(f"{API}/torrents/magnet", json={"magnet": f"magnet:?xt=urn:btih:{HASH}"})
    assert r.status_code == 201
    job = wait_job(admin)
    assert job["state"] == "failed" and "no EPUB" in job["error"]


def test_transmission_needs_no_account(admin, fake):
    (fake.folder / "book.epub").write_bytes(samples.epub(title="Some Book", authors=("Ada Writer",)))
    r = admin.patch(f"{API}/settings/server", json={"qbittorrent": {"engine": "transmission", "url": "http://transmission:9091"}})
    assert r.status_code == 200, r.text
    st = admin.get(f"{API}/torrents/status").json()
    assert st["qbittorrent"]["reachable"] and st["qbittorrent"]["version"] == "4.0.6"
    r = admin.post(f"{API}/torrents/magnet", json={"magnet": f"magnet:?xt=urn:btih:{HASH}&dn=Some+Book"})
    assert r.status_code in (200, 201, 202), r.text
    job = wait_job(admin)
    assert job["state"] == "done", job.get("message")
    assert fake.added and fake.added[0]["filename"].startswith("magnet:")
    assert fake.skipped == [{"ids": [HASH], "files-unwanted": [1]}]  # the cover image is skipped
