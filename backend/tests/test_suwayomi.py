"""Phase 3: Mihon-style sources through Suwayomi (with a pretend Suwayomi; no internet)."""

import os
import time
import zipfile

import pytest

from honkura.sources import suwayomi

from .fake_suwayomi import SOURCE, URL, FakeSuwayomi
from .test_library import API


@pytest.fixture
def sw(admin, monkeypatch):
    fake = FakeSuwayomi()
    admin.app.state.http = fake.client()
    monkeypatch.setattr("honkura.downloader.new_client", fake.client)
    monkeypatch.setattr("honkura.follow.new_client", fake.client)
    r = admin.patch(f"{API}/settings/server", json={"suwayomi": {"url": URL}})
    assert r.status_code == 200, r.text
    yield fake
    suwayomi.configure("")


def browse_source(admin, sw) -> int:
    r = admin.post(f"{API}/suwayomi/sources", json={"remote_source": SOURCE})
    assert r.status_code == 201, r.text
    return r.json()["source_id"]


def wait_downloads(client, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        jobs = client.get(f"{API}/jobs?kind=download&page_size=200").json()["items"]
        if jobs and all(j["state"] in ("done", "failed", "cancelled") for j in jobs):
            return jobs
        time.sleep(0.1)
    raise AssertionError("downloads did not finish")


def test_status(admin, sw):
    s = admin.get(f"{API}/suwayomi/status").json()
    assert s == {"configured": True, "reachable": True, "version": "v2.4.0", "error": None}


def test_not_configured(admin):
    suwayomi.configure("")
    s = admin.get(f"{API}/suwayomi/status").json()
    assert s["configured"] is False and s["reachable"] is False


def test_admin_only(admin, make_user, sw):
    friend, _ = make_user()
    for path in ("status", "stores", "extensions", "sources"):
        assert friend.get(f"{API}/suwayomi/{path}").status_code == 403


def test_repositories(admin, sw):
    url = "https://example.test/index.min.json"
    assert admin.post(f"{API}/suwayomi/stores", json={"index_url": "http://plain.test/x.json"}).status_code == 422
    r = admin.post(f"{API}/suwayomi/stores", json={"index_url": url})
    assert r.status_code == 201 and r.json() == [{"name": "Repo", "index_url": url}]
    assert admin.delete(f"{API}/suwayomi/stores", params={"index_url": url}).status_code == 204
    assert admin.get(f"{API}/suwayomi/stores").json() == []


def test_extensions_install_and_uninstall(admin, sw):
    exts = admin.get(f"{API}/suwayomi/extensions?refresh=true").json()
    assert [e["installed"] for e in exts] == [True, False]  # installed first
    assert exts[0]["icon_url"].startswith("/api/v1/suwayomi/icon?path=")
    assert admin.get(exts[0]["icon_url"]).status_code == 200
    pkg = exts[1]["pkg_name"]
    assert admin.post(f"{API}/suwayomi/extensions/{pkg}/install").json()["installed"] is True
    assert admin.post(f"{API}/suwayomi/extensions/{pkg}/uninstall").json()["installed"] is False


def test_icon_proxy_refuses_other_paths(admin, sw):
    assert admin.get(f"{API}/suwayomi/icon", params={"path": "/api/v1/settings"}).status_code == 400


def test_pick_sources_for_browse(admin, sw):
    remote = admin.get(f"{API}/suwayomi/sources").json()
    assert {s["display_name"] for s in remote} == {"Local source", "MangaDex (EN)"}
    assert all(s["source_id"] is None for s in remote)

    sid = browse_source(admin, sw)
    assert browse_source(admin, sw) == sid  # adding again reuses it
    src = next(s for s in admin.get(f"{API}/sources").json() if s["id"] == sid)
    assert src["adapter"] == "suwayomi" and src["name"] == "MangaDex (EN)"
    assert src["settings"] == {"remote_source": SOURCE, "lang": "en"}
    marked = {s["display_name"]: s["source_id"] for s in admin.get(f"{API}/suwayomi/sources").json()}
    assert marked["MangaDex (EN)"] == sid

    assert admin.delete(f"{API}/suwayomi/sources/{sid}").status_code == 204
    assert sid not in [s["id"] for s in admin.get(f"{API}/sources").json()]


def test_browse_preview_and_covers(admin, sw):
    sid = browse_source(admin, sw)
    page = admin.get(f"{API}/sources/{sid}/popular").json()
    [item] = page["items"]
    assert item["title"] == "Prison Romance" and item["remote_id"] == "21" and item["author"] == "Moon"
    assert admin.get(item["cover_url"]).status_code == 200  # Suwayomi's own cover path, via Honkura
    bad = admin.get(f"{API}/sources/{sid}/image", params={"url": "https://evil.test/x.png"})
    assert bad.status_code == 400
    assert admin.get(f"{API}/sources/{sid}/search?q=prison").json()["items"][0]["remote_id"] == "21"

    detail = admin.get(f"{API}/sources/{sid}/series?remote_id=21").json()
    assert detail["author"] == "Moon, Hye" and detail["status"] == "ongoing" and detail["tags"] == ["Drama"]
    assert detail["url"] == "https://example.test/title/21"
    numbers = [(c["number"], c["language"], c["title"]) for c in detail["chapters"]]
    assert numbers == [(0.0, "en", "Oneshot"), (1.0, "en", "Ch.1"), (2.0, "en", "Ch.2")]
    assert detail["chapters"][2]["page_count"] == 3 and detail["chapters"][1]["page_count"] is None


def test_add_and_download_a_chapter(admin, sw, settings):
    sid = browse_source(admin, sw)
    r = admin.post(f"{API}/sources/{sid}/add", json={"remote_id": "21"})
    assert r.status_code == 200, r.text
    series_id = r.json()["series_id"]
    series = admin.get(f"{API}/series/{series_id}").json()
    assert series["cover_url"] and series["sources"][0]["name"] == "MangaDex (EN)"

    ch1 = next(c for c in admin.get(f"{API}/series/{series_id}/chapters").json() if c["number"] == 1.0)
    admin.post(f"{API}/downloads", json={"series_id": series_id, "chapter_ids": [ch1["id"]]})
    [job] = wait_downloads(admin)
    assert job["state"] == "done", job
    assert job["source_name"] == "MangaDex (EN)"

    path = settings.data_dir / "manga" / "Prison Romance"
    [cbz] = [p for p in path.iterdir() if p.suffix == ".cbz"]
    with zipfile.ZipFile(cbz) as zf:
        assert len([n for n in zf.namelist() if n.endswith(".png")]) == 3
        assert "ComicInfo.xml" in zf.namelist()
    assert admin.get(f"{API}/chapters/{ch1['id']}/pages/1").status_code == 200


def test_broken_extension_shows_degraded(admin, sw):
    sid = browse_source(admin, sw)
    sw.broken = True
    for _ in range(3):
        r = admin.get(f"{API}/sources/{sid}/popular")
        assert r.status_code == 502
    assert r.json()["message"] == "The source said: HTTP error 503"
    src = next(s for s in admin.get(f"{API}/sources").json() if s["id"] == sid)
    assert src["health"] == "degraded"
    sw.broken = False
    admin.get(f"{API}/sources/{sid}/popular")
    src = next(s for s in admin.get(f"{API}/sources").json() if s["id"] == sid)
    assert src["health"] == "ok"


def test_failed_download_from_broken_extension(admin, sw):
    sid = browse_source(admin, sw)
    series_id = admin.post(f"{API}/sources/{sid}/add", json={"remote_id": "21"}).json()["series_id"]
    sw.broken = True
    admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    jobs = wait_downloads(admin)
    assert all(j["state"] == "failed" for j in jobs) and "pages failed" in jobs[0]["error"]


def test_suwayomi_down(admin, sw):
    sid = browse_source(admin, sw)
    admin.patch(f"{API}/settings/server", json={"suwayomi": {"url": "http://127.0.0.1:9"}})
    import httpx
    admin.app.state.http = httpx.AsyncClient()  # a real client: nothing listens on port 9
    r = admin.get(f"{API}/sources/{sid}/popular")
    assert r.status_code == 502 and "Could not reach Suwayomi" in r.json()["message"]
    assert admin.get(f"{API}/suwayomi/status").json()["reachable"] is False


def test_basic_login(admin, sw):
    sw.auth = ("me", "pw")
    s = admin.get(f"{API}/suwayomi/status").json()
    assert s["reachable"] is False and "login" in s["error"]
    admin.patch(f"{API}/settings/server", json={"suwayomi": {"username": "me", "password": "pw"}})
    assert admin.get(f"{API}/suwayomi/status").json()["reachable"] is True


def test_ui_login_token(admin, sw):
    sw.auth = ("me", "pw")
    sw.ui_login = True
    admin.patch(f"{API}/settings/server", json={"suwayomi": {"username": "me", "password": "pw"}})
    assert admin.get(f"{API}/suwayomi/status").json()["reachable"] is True
    sid = browse_source(admin, sw)
    assert admin.get(f"{API}/sources/{sid}/popular").status_code == 200


def test_follow_checks_a_suwayomi_series(admin, sw):
    from .test_catalogue import run_checks
    sid = browse_source(admin, sw)
    series_id = admin.post(f"{API}/sources/{sid}/add", json={"remote_id": "21"}).json()["series_id"]
    admin.put(f"{API}/series/{series_id}/follow", json={"follow": True})
    sw.chapters[21].append({"id": 4, "chapterNumber": 3.0, "name": "Ch.3", "scanlator": "Group",
                            "uploadDate": "1704584733000", "pageCount": 3, "sourceOrder": 4})
    run_checks(admin)
    [job] = wait_downloads(admin)
    assert job["state"] == "done" and "Chapter 3" in job["label"]


@pytest.mark.skipif(not os.environ.get("HONKURA_SUWAYOMI_LIVE"), reason="set HONKURA_SUWAYOMI_LIVE=url:source_id")
def test_live_suwayomi(admin):
    """Against a real Suwayomi with an extension installed, e.g.
    HONKURA_SUWAYOMI_LIVE=http://127.0.0.1:4567:2499283573021220255"""
    url, _, source = os.environ["HONKURA_SUWAYOMI_LIVE"].rpartition(":")
    admin.patch(f"{API}/settings/server", json={"suwayomi": {"url": url}})
    try:
        assert admin.get(f"{API}/suwayomi/status").json()["reachable"] is True
        sid = admin.post(f"{API}/suwayomi/sources", json={"remote_source": source}).json()["source_id"]
        [first, *_] = admin.get(f"{API}/sources/{sid}/popular").json()["items"]
        detail = admin.get(f"{API}/sources/{sid}/series?remote_id={first['remote_id']}").json()
        assert detail["title"]
    finally:
        suwayomi.configure("")
