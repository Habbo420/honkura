"""Websites to browse for magnet links."""

from .test_library import API


def test_add_list_remove(admin, make_user):
    assert admin.get(f"{API}/websites").json() == []
    r = admin.post(f"{API}/websites", json={"name": "My Books", "url": "books.example.com/library"})
    assert r.status_code == 201, r.text
    site = r.json()
    assert site["url"] == "https://books.example.com/library"  # https added when missing
    assert admin.post(f"{API}/websites", json={"name": "Again", "url": "https://books.example.com/library/"}).status_code == 409
    assert admin.post(f"{API}/websites", json={"name": "Bad", "url": "javascript:alert(1)"}).status_code == 422
    friend, _ = make_user(can_add_sources=False)
    assert [w["name"] for w in friend.get(f"{API}/websites").json()] == ["My Books"]  # everyone can see them
    assert friend.post(f"{API}/websites", json={"name": "X", "url": "https://x.test"}).status_code == 403
    assert friend.delete(f"{API}/websites/{site['id']}").status_code == 403
    assert admin.delete(f"{API}/websites/{site['id']}").status_code == 204
    assert admin.delete(f"{API}/websites/{site['id']}").status_code == 404
