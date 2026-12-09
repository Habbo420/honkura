"""Phase 1.1: folders, database, health, error format."""

import sqlite3

from honkura.storage import SUBFOLDERS, data_path

import pytest


def test_folders_and_database_created(client, settings):
    for sub in SUBFOLDERS:
        assert (settings.data_dir / sub).is_dir()
    assert settings.db_path.is_file()
    con = sqlite3.connect(settings.db_path)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"user", "session", "series", "chapter", "book", "book_file", "library_entry",
            "folder", "folder_item", "chapter_read", "progress", "alembic_version"} <= tables
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_restart_keeps_data(settings):
    from fastapi.testclient import TestClient
    from honkura.main import create_app

    with TestClient(create_app(settings)) as c:
        assert c.post("/api/v1/auth/register", json={"username": "boss", "password": "adminpass1"}).status_code == 201
    with TestClient(create_app(settings)) as c:  # migrations run again, nothing lost
        assert c.get("/api/v1/auth/setup").json() == {"needs_setup": False}


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["database"] == "ok" and body["data_dir_writable"]


def test_error_format(client):
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
    r = client.post("/api/v1/auth/login", json={"username": "x"})
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_input" and "password" in r.json()["message"]


def test_no_frontend_message(client):
    r = client.get("/")
    assert r.status_code == 200 and "/api/docs" in r.text
    assert client.get("/favicon.ico").status_code == 204


def test_frontend_served(settings, tmp_path):
    from fastapi.testclient import TestClient
    from honkura.main import create_app

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "a.js").write_text("js")
    (tmp_path / "secret.txt").write_text("secret")
    settings.frontend_dir = dist
    with TestClient(create_app(settings)) as c:
        assert c.get("/library/123").text == "<html>app</html>"  # app routes fall back to index
        r = c.get("/assets/a.js")
        assert r.text == "js" and "immutable" in r.headers["cache-control"]
        assert "secret" not in c.get("/../secret.txt").text


def test_data_path_refuses_escape(settings):
    assert data_path(settings, "manga", "x").is_relative_to(settings.data_dir.resolve())
    with pytest.raises(ValueError):
        data_path(settings, "..", "etc")
