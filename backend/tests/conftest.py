import pytest
from fastapi.testclient import TestClient

from honkura.api import auth as auth_api
from honkura.config import Settings
from honkura.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", db_dir=tmp_path / "db", frontend_dir=tmp_path / "nofrontend",
                    background_checks=False)


@pytest.fixture
def client(settings):
    auth_api._failures.clear()
    with TestClient(create_app(settings)) as c:
        yield c


def login(client, username, password, **extra):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password, **extra})


@pytest.fixture
def admin(client):
    """A client logged in as the first (admin) account."""
    r = client.post("/api/v1/auth/register", json={"username": "Boss", "password": "adminpass1"})
    assert r.status_code == 201, r.text
    return client


@pytest.fixture
def make_user(admin, settings):
    """Create a normal account and return a separate client logged in as it."""
    clients = []

    def _make(username="friend", password="friendpass1", **flags):
        r = admin.post("/api/v1/users", json={"username": username, "password": password, **flags})
        assert r.status_code == 201, r.text
        c = TestClient(admin.app)
        c.__enter__()
        clients.append(c)
        assert login(c, username, password).status_code == 200
        return c, r.json()

    yield _make
    for c in clients:
        c.__exit__(None, None, None)
