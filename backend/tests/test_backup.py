"""Phase 5: database backups."""

import gzip
import sqlite3

import pytest

from honkura import backup

from .test_library import API


def test_backup_now_download_and_prune(admin, settings, make_user):
    assert admin.get(f"{API}/backups").json()["items"] == []
    r = admin.post(f"{API}/backups")
    assert r.status_code == 201, r.text
    items = r.json()["items"]
    assert len(items) == 1 and items[0]["size"] > 0
    dl = admin.get(f"{API}/backups/{items[0]['name']}")
    assert dl.status_code == 200 and gzip.decompress(dl.content).startswith(b"SQLite format 3")
    assert admin.get(f"{API}/backups/..%2Fhoncura.db").status_code == 404
    friend, _ = make_user()
    assert friend.get(f"{API}/backups").status_code == 403
    assert friend.post(f"{API}/backups").status_code == 403

    # Older ones are trimmed to the number to keep.
    folder = backup.folder(settings)
    for day in range(1, 6):
        (folder / f"honkura-2020010{day}-000000.db.gz").write_bytes(b"x")
    s = admin.patch(f"{API}/backups/settings", json={"keep": 2}).json()
    assert s["keep"] == 2
    admin.post(f"{API}/backups")
    names = [i["name"] for i in admin.get(f"{API}/backups").json()["items"]]
    assert len(names) == 2 and not names[0].startswith("honkura-2020")  # newest two kept
    assert "honkura-20200101-000000.db.gz" not in names


def test_restore_brings_back_earlier_data(admin, settings):
    admin.post(f"{API}/folders", json={"name": "Before"})
    path = backup.make_backup(settings)
    admin.post(f"{API}/folders", json={"name": "After"})
    admin.__exit__(None, None, None)  # stop the server like a real restore would
    msg = backup.restore(settings, path)
    assert "Restored" in msg and "kept as" in msg
    con = sqlite3.connect(settings.db_path)
    names = [r[0] for r in con.execute("select name from folder order by id")]
    con.close()
    assert names == ["Before"]


def test_restore_refuses_bad_files(settings, tmp_path):
    bad = tmp_path / "x.db.gz"
    bad.write_bytes(b"not a backup")
    with pytest.raises(backup.BackupError):
        backup.restore(settings, bad)
    with pytest.raises(backup.BackupError):
        backup.restore(settings, tmp_path / "missing.db.gz")
