"""Phase 1.2: accounts (A1, A2, A4)."""

from fastapi.testclient import TestClient

from honkura.deps import require_permission

from .conftest import login


# ---------- A1: first user becomes admin ----------

def test_setup_flow(client):
    assert client.get("/api/v1/auth/setup").json() == {"needs_setup": True}
    r = client.post("/api/v1/auth/register", json={"username": "Boss", "password": "adminpass1"})
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["username"] == "boss" and user["role"] == "admin"
    assert client.get("/api/v1/auth/me").json()["username"] == "boss"  # logged in by the cookie
    assert client.get("/api/v1/auth/setup").json() == {"needs_setup": False}


def test_registration_closed_after_first(admin):
    other = TestClient(admin.app)
    r = other.post("/api/v1/auth/register", json={"username": "sneaky", "password": "password123"})
    assert r.status_code == 403 and r.json()["code"] == "registration_closed"


def test_register_validation(client):
    assert client.post("/api/v1/auth/register", json={"username": "a", "password": "adminpass1"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={"username": "abc", "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={"username": "a b c", "password": "adminpass1"}).status_code == 422


# ---------- A2: login, cookie, logout ----------

def test_login_logout(admin):
    c = TestClient(admin.app)
    assert c.get("/api/v1/auth/me").status_code == 401
    r = login(c, "BOSS", "adminpass1")  # username is not case sensitive
    assert r.status_code == 200 and r.json()["token"] is None
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/v1/auth/me").status_code == 200
    assert c.post("/api/v1/auth/logout").status_code == 204
    c.cookies.clear()
    assert c.get("/api/v1/auth/me").status_code == 401


def test_logout_really_ends_session(admin):
    c = TestClient(admin.app)
    token = login(c, "boss", "adminpass1", want_token=True).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert c.get("/api/v1/auth/me", headers=h).status_code == 200
    assert c.post("/api/v1/auth/logout", headers=h).status_code == 204
    assert TestClient(admin.app).get("/api/v1/auth/me", headers=h).status_code == 401


def test_wrong_password_and_unknown_user_look_the_same(admin):
    c = TestClient(admin.app)
    a = login(c, "boss", "wrongpass1")
    b = login(c, "nobody", "wrongpass1")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_lockout_after_five_failures(admin):
    c = TestClient(admin.app)
    for _ in range(5):
        assert login(c, "boss", "wrongpass1").status_code == 401
    r = login(c, "boss", "adminpass1")
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"


def test_bearer_token_for_apps(admin):
    c = TestClient(admin.app)
    token = login(c, "boss", "adminpass1", want_token=True, device="android").json()["token"]
    assert token
    bare = TestClient(admin.app)
    assert bare.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_change_password_logs_out_other_devices(admin):
    phone = TestClient(admin.app)
    assert login(phone, "boss", "adminpass1").status_code == 200
    r = admin.post("/api/v1/auth/password", json={"current_password": "adminpass1", "new_password": "newpass123"})
    assert r.status_code == 204
    assert admin.get("/api/v1/auth/me").status_code == 200  # this device stays logged in
    assert phone.get("/api/v1/auth/me").status_code == 401  # others are logged out
    assert login(TestClient(admin.app), "boss", "newpass123").status_code == 200


def test_change_password_needs_current(admin):
    r = admin.post("/api/v1/auth/password", json={"current_password": "nope12345", "new_password": "newpass123"})
    assert r.status_code == 400


# ---------- admin user management ----------

def test_admin_creates_and_lists_users(admin, make_user):
    friend, info = make_user("Friend")
    assert info["role"] == "user" and info["can_download"] and not info["can_torrent"]
    r = admin.get("/api/v1/users")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and [u["username"] for u in body["items"]] == ["boss", "friend"]
    assert "password_hash" not in body["items"][0]


def test_duplicate_username(admin, make_user):
    make_user("friend")
    r = admin.post("/api/v1/users", json={"username": "FRIEND", "password": "password123"})
    assert r.status_code == 409 and r.json()["code"] == "username_taken"


def test_normal_user_cannot_manage_users(make_user):
    friend, _ = make_user()
    assert friend.get("/api/v1/users").status_code == 403
    assert friend.post("/api/v1/users", json={"username": "x2x", "password": "password123"}).status_code == 403
    assert friend.patch("/api/v1/users/1", json={"role": "user"}).status_code == 403


def test_disable_logs_user_out_and_blocks_login(admin, make_user):
    friend, info = make_user()
    assert admin.patch(f"/api/v1/users/{info['id']}", json={"disabled": True}).json()["disabled"]
    assert friend.get("/api/v1/auth/me").status_code == 401
    r = login(TestClient(admin.app), "friend", "friendpass1")
    assert r.status_code == 403 and r.json()["code"] == "account_disabled"


def test_admin_resets_password(admin, make_user):
    friend, info = make_user()
    assert admin.patch(f"/api/v1/users/{info['id']}", json={"password": "resetpass1"}).status_code == 200
    assert friend.get("/api/v1/auth/me").status_code == 401
    assert login(TestClient(admin.app), "friend", "resetpass1").status_code == 200


def test_last_admin_is_protected(admin, make_user):
    me = admin.get("/api/v1/auth/me").json()
    for body in ({"role": "user"}, {"disabled": True}):
        r = admin.patch(f"/api/v1/users/{me['id']}", json=body)
        assert r.status_code == 409 and r.json()["code"] == "last_admin"
    assert admin.delete(f"/api/v1/users/{me['id']}").status_code == 409
    # With a second admin, the first one can step down.
    _, other = make_user("second", role="admin")
    assert admin.patch(f"/api/v1/users/{me['id']}", json={"role": "user"}).status_code == 200


def test_delete_user(admin, make_user):
    friend, info = make_user()
    assert admin.delete(f"/api/v1/users/{info['id']}").status_code == 204
    assert friend.get("/api/v1/auth/me").status_code == 401
    assert admin.get(f"/api/v1/users/{info['id']}").status_code == 404


# ---------- A4: per-user permissions ----------

def test_permission_flags(admin, make_user):
    app = admin.app
    check = require_permission("can_torrent")

    @app.get("/api/v1/_test/torrent")
    def _probe(user=__import__("fastapi").Depends(check)):
        return {"ok": True}

    # move the probe route ahead of the catch-all routes
    app.router.routes.insert(0, app.router.routes.pop())

    friend, info = make_user()
    assert friend.get("/api/v1/_test/torrent").status_code == 403
    admin.patch(f"/api/v1/users/{info['id']}", json={"can_torrent": True})
    assert friend.get("/api/v1/_test/torrent").status_code == 200
    assert admin.get("/api/v1/_test/torrent").status_code == 200  # admins always pass


def test_each_person_can_hide_manga_or_books(admin):
    me = admin.get("/api/v1/auth/me").json()
    assert me["show_manga"] is True and me["show_books"] is True
    r = admin.patch("/api/v1/auth/me", json={"show_books": False})
    assert r.status_code == 200 and r.json()["show_books"] is False and r.json()["show_manga"] is True
    assert admin.get("/api/v1/auth/me").json()["show_books"] is False
    # at least one stays on
    assert admin.patch("/api/v1/auth/me", json={"show_manga": False}).status_code == 400
    assert admin.patch("/api/v1/auth/me", json={"show_books": True, "show_manga": False}).json()["show_manga"] is False
