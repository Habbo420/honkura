"""Phase 2: sources, browse, add to library, download queue (B1, B3, B4, B5, D1, D2)."""

import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from honkura.downloader import ATTEMPTS
from honkura.models import Job, Source
from honkura.sources import registry

from .fake_source import STATE, FakeSource
from .test_library import API


@pytest.fixture(autouse=True)
def fake_adapter(monkeypatch):
    monkeypatch.setitem(registry.ADAPTERS, "fake", FakeSource)
    monkeypatch.setattr("honkura.downloader.ATTEMPTS", 3)
    STATE.reset()
    yield
    STATE.reset()


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    import honkura.downloader as d

    async def quick_retry(make_call):
        for attempt in range(1, d.ATTEMPTS + 1):
            try:
                return await make_call()
            except d.SourceError:
                if attempt == d.ATTEMPTS:
                    raise
    monkeypatch.setattr(d, "_retry", quick_retry)


@pytest.fixture
def fake(admin):
    """Install the fake source and return its id."""
    with admin.app.state.db.SessionLocal() as db:
        row = Source(adapter="fake", name="Fake", enabled=True, position=1, settings={"languages": ["en"]})
        db.add(row)
        db.commit()
        return row.id


def wait_jobs(client, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        jobs = client.get(f"{API}/jobs?kind=download&page_size=200").json()["items"]
        if jobs and all(j["state"] in ("done", "failed", "cancelled", "paused") for j in jobs):
            return jobs
        time.sleep(0.1)
    raise AssertionError(f"jobs did not finish: {jobs}")


def add(client, source_id, remote_id="s1"):
    r = client.post(f"{API}/sources/{source_id}/add", json={"remote_id": remote_id})
    assert r.status_code == 200, r.text
    return r.json()["series_id"]


# ---------- sources ----------

def test_no_source_is_installed_by_default(admin):
    assert admin.get(f"{API}/sources").json() == []


def test_browse_and_search(admin, fake):
    pop = admin.get(f"{API}/sources/{fake}/popular").json()
    assert [s["title"] for s in pop["items"]] == ["Fake Saga", "Other Tale"] and pop["has_next"] is False
    found = admin.get(f"{API}/sources/{fake}/search?q=other").json()["items"]
    assert [s["title"] for s in found] == ["Other Tale"] and found[0]["series_id"] is None


def test_preview_then_add(admin, fake, settings):
    pre = admin.get(f"{API}/sources/{fake}/series?remote_id=s1").json()
    assert pre["title"] == "Fake Saga" and pre["series_id"] is None and len(pre["chapters"]) == 3
    assert admin.get(f"{API}/library").json()["total"] == 0  # previewing adds nothing

    series_id = add(admin, fake)
    s = admin.get(f"{API}/series/{series_id}").json()
    assert s["in_library"] and s["author"] == "Fake Author" and s["tags"] == ["Action"]
    assert s["sources"] == [{"source_id": fake, "name": "Fake", "remote_id": "s1"}]
    assert s["cover_url"] and s["chapter_count"] == 0  # nothing downloaded yet
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert [(c["number"], c["downloaded"], c["downloadable"], c["group"]) for c in chapters] == [
        (1.0, False, True, "Fake Group"), (2.0, False, True, "Fake Group"), (3.0, False, True, "Fake Group")]

    pre = admin.get(f"{API}/sources/{fake}/series?remote_id=s1").json()
    assert pre["series_id"] == series_id and pre["in_library"]
    assert admin.get(f"{API}/sources/{fake}/popular").json()["items"][0]["series_id"] == series_id
    assert add(admin, fake) == series_id  # adding twice reuses the series


def test_add_links_to_uploaded_series_with_same_title(admin, fake):
    from .test_library import upload
    from . import samples
    [res] = upload(admin, ("Fake Saga c1.cbz", samples.cbz(2)))
    series_id = add(admin, fake)
    assert series_id == res["series_id"]
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert [c["downloaded"] for c in chapters] == [True, False, False]  # chapter 1 was uploaded


def test_download_all_missing(admin, fake, settings):
    series_id = add(admin, fake)
    r = admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    assert r.status_code == 202 and r.json()["queued"] == 3
    jobs = wait_jobs(admin)
    assert [j["state"] for j in jobs] == ["done"] * 3, jobs
    assert jobs[-1]["label"] == "Fake Saga · Chapter 1"

    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert all(c["downloaded"] and c["page_count"] == 4 for c in chapters)
    path = settings.data_dir / "manga" / "Fake Saga" / "c002-en.cbz"
    with zipfile.ZipFile(path) as zf:
        assert zf.namelist() == ["001.png", "002.png", "003.png", "004.png", "ComicInfo.xml"]
        assert b"<Series>Fake Saga</Series>" in zf.read("ComicInfo.xml")
    page = admin.get(f"{API}/chapters/{chapters[0]['id']}/pages/1")
    assert page.status_code == 200 and page.content.startswith(b"\x89PNG")
    assert admin.get(f"{API}/library").json()["items"][0]["unread_count"] == 3
    assert list((settings.data_dir / "tmp").glob("dl-*")) == []

    # Nothing left to download; queueing again does nothing.
    assert admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True}).json()["queued"] == 0


def test_download_selected(admin, fake):
    series_id = add(admin, fake)
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    r = admin.post(f"{API}/downloads", json={"series_id": series_id, "chapter_ids": [chapters[1]["id"]]})
    assert r.json()["queued"] == 1
    wait_jobs(admin)
    states = [c["downloaded"] for c in admin.get(f"{API}/series/{series_id}/chapters").json()]
    assert states == [False, True, False]


def test_download_needs_permission(admin, fake, make_user):
    series_id = add(admin, fake)
    viewer, _ = make_user("viewer", can_download=False)
    r = viewer.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    assert r.status_code == 403
    # Browsing and adding to the library are still fine.
    assert viewer.get(f"{API}/sources/{fake}/popular").status_code == 200
    assert add(viewer, fake) == series_id


def test_flaky_pages_are_retried(admin, fake):
    STATE.fail_pages = 2
    series_id = add(admin, fake)
    admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    assert all(j["state"] == "done" for j in wait_jobs(admin))


def test_broken_source_fails_with_reason_and_goes_degraded(admin, fake):
    series_id = add(admin, fake)
    STATE.always_fail = True
    admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    jobs = wait_jobs(admin)
    assert all(j["state"] == "failed" and "HTTP 503" in j["error"] for j in jobs)
    src = next(s for s in admin.get(f"{API}/sources").json() if s["id"] == fake)
    assert src["health"] == "degraded" and "503" in src["last_error"]
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert all(c["download_state"] == "failed" for c in chapters)

    # Source works again: retry one, and the source becomes healthy.
    STATE.always_fail = False
    r = admin.post(f"{API}/jobs/{jobs[0]['id']}/retry")
    assert r.status_code == 200
    end = time.time() + 20
    while time.time() < end:  # the retried job finishes in the background
        jobs = wait_jobs(admin)
        if sum(j["state"] == "done" for j in jobs) == 1:
            break
        time.sleep(0.1)
    assert sum(j["state"] == "done" for j in jobs) == 1
    assert next(s for s in admin.get(f"{API}/sources").json() if s["id"] == fake)["health"] == "ok"


def test_bad_image_fails(admin, fake):
    STATE.bad_image = True
    series_id = add(admin, fake)
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    admin.post(f"{API}/downloads", json={"series_id": series_id, "chapter_ids": [chapters[0]["id"]]})
    [job] = wait_jobs(admin)
    assert job["state"] == "failed" and "not an image" in job["error"]


def test_browse_errors_mark_health(admin, fake):
    STATE.always_fail = True
    for _ in range(3):
        r = admin.get(f"{API}/sources/{fake}/popular")
        assert r.status_code == 502 and r.json()["code"] == "source_error"
    assert next(s for s in admin.get(f"{API}/sources").json() if s["id"] == fake)["health"] == "degraded"
    STATE.always_fail = False
    admin.get(f"{API}/sources/{fake}/popular")
    assert next(s for s in admin.get(f"{API}/sources").json() if s["id"] == fake)["health"] == "ok"


def test_pause_resume_cancel_running_download(admin, fake):
    STATE.series["s1"]["pages"] = 12
    STATE.page_delay = 0.15
    series_id = add(admin, fake)
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    job_id = admin.post(f"{API}/downloads", json={"series_id": series_id, "chapter_ids": [chapters[0]["id"]]}).json()["job_ids"][0]
    for _ in range(100):
        if admin.get(f"{API}/jobs/{job_id}").json()["state"] == "running":
            break
        time.sleep(0.05)
    assert admin.post(f"{API}/jobs/{job_id}/pause").json()["state"] == "paused"
    time.sleep(1.2)
    job = admin.get(f"{API}/jobs/{job_id}").json()
    assert job["state"] == "paused"
    assert not admin.get(f"{API}/series/{series_id}/chapters").json()[0]["downloaded"]
    assert admin.get(f"{API}/series/{series_id}/chapters").json()[0]["download_state"] == "paused"

    STATE.page_delay = 0
    assert admin.post(f"{API}/jobs/{job_id}/resume").json()["state"] == "queued"
    [job] = wait_jobs(admin)
    assert job["state"] == "done"
    assert admin.get(f"{API}/series/{series_id}/chapters").json()[0]["downloaded"]

    # Cancel a queued job; a done job can't be cancelled.
    assert admin.post(f"{API}/jobs/{job_id}/cancel").status_code == 409


def test_job_controls_state_rules(admin, fake):
    with admin.app.state.db.SessionLocal() as db:
        job = Job(user_id=1, kind="download", state="paused", params={"label": "x"})
        db.add(job)
        db.commit()
        job_id = job.id
    assert admin.post(f"{API}/jobs/{job_id}/retry").status_code == 409
    assert admin.post(f"{API}/jobs/{job_id}/cancel").json()["state"] == "cancelled"
    assert admin.post(f"{API}/jobs/{job_id}/pause").status_code == 409
    assert admin.delete(f"{API}/jobs/finished").status_code == 204
    assert admin.get(f"{API}/jobs/{job_id}").status_code == 404


def test_jobs_are_per_user(admin, fake, make_user):
    series_id = add(admin, fake)
    admin.post(f"{API}/downloads", json={"series_id": series_id, "all_missing": True})
    friend, _ = make_user()
    assert friend.get(f"{API}/jobs?kind=download").json()["total"] == 0
    job_id = admin.get(f"{API}/jobs?kind=download").json()["items"][0]["id"]
    assert friend.post(f"{API}/jobs/{job_id}/cancel").status_code == 404
    wait_jobs(admin)


def test_refresh_finds_new_chapters(admin, fake):
    series_id = add(admin, fake)
    STATE.series["s1"]["chapters"].append(("c4", 4.0))
    r = admin.post(f"{API}/series/{series_id}/refresh")
    assert r.status_code == 200 and r.json()["new_chapters"] == 1
    assert admin.post(f"{API}/series/{series_id}/refresh").json()["new_chapters"] == 0
    assert len(admin.get(f"{API}/series/{series_id}/chapters").json()) == 4


def test_refresh_uploaded_series_explains(admin):
    from .test_library import upload
    from . import samples
    [res] = upload(admin, ("Hand Made c1.cbz", samples.cbz(1)))
    r = admin.post(f"{API}/series/{res['series_id']}/refresh")
    assert r.status_code == 409 and r.json()["code"] == "no_source"


def test_admin_source_settings(admin, fake, make_user):
    friend, _ = make_user()
    assert friend.patch(f"{API}/sources/{fake}", json={"enabled": False}).status_code == 403
    assert "settings" not in friend.get(f"{API}/sources").json()[0] or friend.get(f"{API}/sources").json()[0]["settings"] is None

    r = admin.patch(f"{API}/sources/{fake}", json={"settings": {"languages": ["en", "fr"]}})
    assert r.status_code == 200 and r.json()["settings"]["languages"] == ["en", "fr"]
    assert admin.patch(f"{API}/sources/{fake}", json={"settings": {"nope": 1}}).status_code == 422
    assert admin.patch(f"{API}/sources/{fake}", json={"settings": {"languages": "en"}}).status_code == 422

    assert admin.patch(f"{API}/sources/{fake}", json={"enabled": False}).json()["enabled"] is False
    assert fake not in [s["id"] for s in friend.get(f"{API}/sources").json()]
    assert friend.get(f"{API}/sources/{fake}/popular").json()["code"] == "source_disabled"


def test_image_proxy_only_allows_source_hosts(admin, fake):
    ok = admin.get(f"{API}/sources/{fake}/image", params={"url": "https://img.fake.test/c.jpg"})
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    for bad in ("https://evil.test/x.jpg", "http://img.fake.test/c.jpg", "file:///etc/passwd",
                "https://127.0.0.1/x", "https://img.fake.test.evil.test/x"):
        assert admin.get(f"{API}/sources/{fake}/image", params={"url": bad}).status_code == 400, bad


def test_jobs_survive_restart(settings, fake_adapter):
    from honkura.main import create_app
    from .conftest import login  # noqa: F401

    with TestClient(create_app(settings)) as c:
        c.post(f"{API}/auth/register", json={"username": "boss", "password": "adminpass1"})
        with c.app.state.db.SessionLocal() as db:
            src = Source(adapter="fake", name="Fake", enabled=True, position=1, settings={})
            db.add(src)
            db.commit()
            src_id = src.id
        series_id = add(c, src_id)
        chapter = c.get(f"{API}/series/{series_id}/chapters").json()[0]
        with c.app.state.db.SessionLocal() as db:  # pretend the server died mid-download
            db.add(Job(user_id=1, kind="download", state="running", series_id=series_id,
                       params={"chapter_id": chapter["id"], "source_id": src_id, "remote_id": "c1", "label": "x"}))
            db.commit()
    with TestClient(create_app(settings)) as c:
        login_r = c.post(f"{API}/auth/login", json={"username": "boss", "password": "adminpass1"})
        assert login_r.status_code == 200
        [job] = wait_jobs(c)
        assert job["state"] == "done"


assert ATTEMPTS == 3  # the plan: up to 3 attempts, then the job fails with the last error


# ---------- reading without downloading ----------

def test_read_a_chapter_without_downloading(admin, fake):
    series_id = add(admin, fake)
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    assert not any(c["downloaded"] for c in chapters)
    cid = chapters[0]["id"]
    pages = admin.get(f"{API}/chapters/{cid}/pages")
    assert pages.status_code == 200 and pages.json()["count"] == 4
    img = admin.get(pages.json()["urls"][0])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content[:4] == b"\x89PNG"
    assert admin.get(f"{API}/chapters/{cid}/pages/99").status_code == 404
    # Nothing was stored: still not downloaded, and no download jobs exist.
    assert not any(c["downloaded"] for c in admin.get(f"{API}/series/{series_id}/chapters").json())
    assert admin.get(f"{API}/jobs?kind=download").json()["total"] == 0
    # Reading still records progress and the read mark.
    r = admin.put(f"{API}/progress/series/{series_id}", json={"device": "t", "chapter_id": cid, "page": 3, "percent": 75,
                                                              "updated_at": "2030-01-01T00:00:00Z"})
    assert r.status_code == 200, r.text


def test_page_list_is_reused_and_bad_sources_report_errors(admin, fake):
    series_id = add(admin, fake)
    cid = admin.get(f"{API}/series/{series_id}/chapters").json()[0]["id"]
    urls = admin.get(f"{API}/chapters/{cid}/pages").json()["urls"]
    STATE.always_fail = True
    r = admin.get(urls[0])
    assert r.status_code == 502 and "503" in r.json()["message"]
    STATE.always_fail = False
    STATE.bad_image = True
    assert admin.get(urls[1]).status_code == 502
    STATE.bad_image = False
    assert admin.get(urls[1]).status_code == 200


def test_disabled_source_cannot_be_read(admin, fake):
    series_id = add(admin, fake)
    cid = admin.get(f"{API}/series/{series_id}/chapters").json()[0]["id"]
    admin.patch(f"{API}/sources/{fake}", json={"enabled": False})
    r = admin.get(f"{API}/chapters/{cid}/pages")
    assert r.status_code == 404 and r.json()["code"] == "not_available"


def test_read_from_preview_does_not_add_to_library(admin, fake):
    r = admin.post(f"{API}/sources/{fake}/read", json={"remote_id": "s1", "chapter_remote_id": "c2"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert admin.get(f"{API}/library").json()["total"] == 0  # not in the library
    assert admin.get(f"{API}/chapters/{out['chapter_id']}/pages").json()["count"] == 4
    again = admin.post(f"{API}/sources/{fake}/read", json={"remote_id": "s1", "chapter_remote_id": "c2"}).json()
    assert again == out  # known now: no second fetch of the series
    assert admin.post(f"{API}/sources/{fake}/read", json={"remote_id": "s1", "chapter_remote_id": "nope"}).status_code == 404


def test_next_chapter_works_for_chapters_read_online(admin, fake):
    series_id = add(admin, fake)  # nothing is downloaded
    chapters = admin.get(f"{API}/series/{series_id}/chapters").json()
    first = admin.get(f"{API}/chapters/{chapters[0]['id']}").json()
    assert first["next_id"] == chapters[1]["id"] and first["prev_id"] is None
    last = admin.get(f"{API}/chapters/{chapters[-1]['id']}").json()
    assert last["next_id"] is None and last["prev_id"] == chapters[-2]["id"]
