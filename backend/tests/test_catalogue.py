"""Phase 3: follow series, timed new-chapter checks, search all sources, fallback sources
(B2, B4, D3, D4) and the server settings page."""

from datetime import timedelta

import pytest

from honkura.follow import FollowChecker, due_series
from honkura.models import SeriesSource, Source, utcnow

from .fake_source import STATE
from .test_library import API
from .test_sources import add, fake, fake_adapter, fast_retries, wait_jobs  # noqa: F401 (fixtures)


@pytest.fixture
def second(admin):
    """A second fake source, to act as a fallback."""
    with admin.app.state.db.SessionLocal() as db:
        row = Source(adapter="fake", name="Fake Two", enabled=True, position=2, settings={"languages": ["en"]})
        db.add(row)
        db.commit()
        return row.id


def no_mangadex(client):
    """Keep tests off the internet: turn the real MangaDex source off."""
    for s in client.get(f"{API}/sources").json():
        if s["adapter"] == "mangadex":
            client.patch(f"{API}/sources/{s['id']}", json={"enabled": False})


def run_checks(client, force=True):
    app = client.app
    return FollowChecker(app.state.settings, app.state.db.SessionLocal, app.state.jobs).run_round(force=force)


# ---------- follow and timed checks ----------


def test_follow_adds_to_library_and_unfollow(admin, make_user, fake):
    sid = add(admin, fake)
    friend, _ = make_user()
    r = friend.put(f"{API}/series/{sid}/follow", json={"follow": True})
    assert r.json() == {"follow": True, "in_library": True}
    assert friend.get(f"{API}/series/{sid}").json()["follow_new_chapters"] is True
    assert friend.get(f"{API}/follow/status").json()["followed"] == 1
    assert friend.put(f"{API}/series/{sid}/follow", json={"follow": False}).json()["follow"] is False
    assert friend.get(f"{API}/series/{sid}").json()["in_library"] is True  # unfollow keeps it


def test_check_finds_and_downloads_new_chapters(admin, fake):
    sid = add(admin, fake)
    admin.put(f"{API}/series/{sid}/follow", json={"follow": True})
    STATE.series["s1"]["chapters"].append(("c4", 4.0))
    assert run_checks(admin) == 1

    jobs = wait_jobs(admin)
    assert len(jobs) == 1 and jobs[0]["state"] == "done" and "Chapter 4" in jobs[0]["label"]
    chapters = {c["number"]: c for c in admin.get(f"{API}/series/{sid}/chapters").json()}
    assert chapters[4.0]["downloaded"] is True
    assert chapters[1.0]["downloaded"] is False  # old chapters are not downloaded by the check


def test_unfollowed_series_are_not_checked(admin, fake):
    add(admin, fake)
    STATE.series["s1"]["chapters"].append(("c4", 4.0))
    assert run_checks(admin) == 0


def test_followers_without_download_permission_get_chapters_but_no_downloads(admin, make_user, fake):
    sid = add(admin, fake)
    friend, _ = make_user(can_download=False)
    friend.put(f"{API}/series/{sid}/follow", json={"follow": True})
    STATE.series["s1"]["chapters"].append(("c4", 4.0))
    run_checks(admin)
    assert admin.get(f"{API}/jobs?kind=download").json()["total"] == 0
    assert 4.0 in [c["number"] for c in friend.get(f"{API}/series/{sid}/chapters").json()]


def test_timer_respects_interval_and_off_switch(admin, fake):
    sid = add(admin, fake)
    admin.put(f"{API}/series/{sid}/follow", json={"follow": True})
    assert run_checks(admin, force=False) == 0  # just added = just checked

    with admin.app.state.db.SessionLocal() as db:
        db.query(SeriesSource).update({SeriesSource.last_checked_at: utcnow() - timedelta(hours=7)})
        db.commit()
        assert due_series(db, 6) == [sid]
    admin.patch(f"{API}/settings/server", json={"check_interval_hours": 0})
    assert run_checks(admin, force=False) == 0  # turned off
    admin.patch(f"{API}/settings/server", json={"check_interval_hours": 6})
    assert run_checks(admin, force=False) == 1
    assert run_checks(admin, force=False) == 0  # checked now, not due again yet


def test_failing_source_is_noted_on_check(admin, fake):
    sid = add(admin, fake)
    admin.put(f"{API}/series/{sid}/follow", json={"follow": True})
    STATE.down.add(fake)
    for _ in range(3):
        run_checks(admin)
    src = next(s for s in admin.get(f"{API}/sources").json() if s["id"] == fake)
    assert src["health"] == "degraded" and "down" in src["last_error"]


def test_check_now_endpoint(admin):
    assert admin.post(f"{API}/follow/check").status_code == 202


# ---------- server settings ----------


def test_server_settings_admin_only_and_password_hidden(admin, make_user):
    friend, _ = make_user()
    assert friend.get(f"{API}/settings/server").status_code == 403
    s = admin.get(f"{API}/settings/server").json()
    assert s["check_interval_hours"] == 6 and s["suwayomi"]["password_set"] is False

    r = admin.patch(f"{API}/settings/server", json={"suwayomi": {
        "url": "http://suwayomi:4567/", "username": "me", "password": "secret"}})
    body = r.json()
    assert body["suwayomi"] == {"url": "http://suwayomi:4567", "username": "me", "password_set": True}
    assert "secret" not in r.text
    assert admin.patch(f"{API}/settings/server", json={"suwayomi": {"url": "ftp://x"}}).status_code == 422
    assert admin.patch(f"{API}/settings/server", json={"check_interval_hours": 0.1}).status_code == 422
    # Changing only the address keeps the password.
    r = admin.patch(f"{API}/settings/server", json={"suwayomi": {"url": "http://other:4567"}})
    assert r.json()["suwayomi"]["password_set"] is True


# ---------- search all sources ----------


def test_search_all_groups_by_source_and_shows_errors(admin, fake, second):
    no_mangadex(admin)
    add(admin, fake, "s2")
    STATE.down.add(second)
    groups = admin.get(f"{API}/search?q=tale").json()
    assert [g["name"] for g in groups] == ["Fake", "Fake Two"]
    assert [i["title"] for i in groups[0]["items"]] == ["Other Tale"] and groups[0]["items"][0]["series_id"]
    assert groups[1]["items"] == [] and "down" in groups[1]["error"]


# ---------- fallback sources ----------


def test_link_fallback_and_switch_failed_download(admin, fake, second):
    sid = add(admin, fake)
    r = admin.post(f"{API}/series/{sid}/sources", json={"source_id": second, "remote_id": "s1"})
    assert r.status_code == 201, r.text
    assert r.json()["priority"] == 1 and r.json()["new_chapters"] == 0  # same chapters, no duplicates
    assert [s["name"] for s in admin.get(f"{API}/series/{sid}").json()["sources"]] == ["Fake", "Fake Two"]

    STATE.down.add(fake)
    chapter = admin.get(f"{API}/series/{sid}/chapters").json()[0]
    admin.post(f"{API}/downloads", json={"series_id": sid, "chapter_ids": [chapter["id"]]})
    [job] = wait_jobs(admin)
    assert job["state"] == "failed" and job["source_name"] == "Fake"
    assert job["alternatives"] == [{"source_id": second, "name": "Fake Two"}]  # offered, not used

    r = admin.post(f"{API}/jobs/{job['id']}/retry", json={"source_id": second})
    assert r.status_code == 200 and r.json()["source_name"] == "Fake Two"
    [job] = wait_jobs(admin)
    assert job["state"] == "done"


def test_retry_with_unknown_source_is_refused(admin, fake, second):
    sid = add(admin, fake)
    STATE.down.add(fake)
    chapter = admin.get(f"{API}/series/{sid}/chapters").json()[0]
    admin.post(f"{API}/downloads", json={"series_id": sid, "chapter_ids": [chapter["id"]]})
    [job] = wait_jobs(admin)
    assert job["alternatives"] == []
    r = admin.post(f"{API}/jobs/{job['id']}/retry", json={"source_id": second})
    assert r.status_code == 409 and r.json()["code"] == "no_alternative"
    assert admin.post(f"{API}/jobs/{job['id']}/retry").status_code == 200  # plain retry still works


def test_reorder_and_unlink(admin, fake, second):
    sid = add(admin, fake)
    admin.post(f"{API}/series/{sid}/sources", json={"source_id": second, "remote_id": "s2"})
    # s2 has chapter 1 only; same number, so it joins the existing chapter 1.
    r = admin.put(f"{API}/series/{sid}/sources/order", json={"source_ids": [second, fake]})
    assert [x["source_id"] for x in r.json()] == [second, fake]
    assert admin.put(f"{API}/series/{sid}/sources/order", json={"source_ids": [second]}).status_code == 422

    assert admin.delete(f"{API}/series/{sid}/sources/{fake}").status_code == 204
    numbers = [c["number"] for c in admin.get(f"{API}/series/{sid}/chapters").json()]
    assert numbers == [1.0]  # chapters only the unlinked source had are gone (none were downloaded)
    assert [s["name"] for s in admin.get(f"{API}/series/{sid}").json()["sources"]] == ["Fake Two"]


def test_cannot_link_a_title_already_linked_elsewhere(admin, fake):
    a = add(admin, fake, "s1")
    add(admin, fake, "s2")
    r = admin.post(f"{API}/series/{a}/sources", json={"source_id": fake, "remote_id": "s2"})
    assert r.status_code == 409 and r.json()["code"] == "linked_elsewhere"
