import time

import pytest

from fetchino.db import Database, Rejected


def enqueue(db, user=2, quota=20, limit=50):
    key = db.request(user, "https://youtu.be/example", "youtube")
    return db.enqueue(user, user, key, "auto", limit, quota, "cache")


def test_one_active_job_and_atomic_quota(db):
    key = enqueue(db, quota=1)
    with pytest.raises(Rejected, match="busy"):
        enqueue(db, quota=1)
    assert db.claim()["id"] == key
    db.finish(key, "success")
    with pytest.raises(Rejected, match="quota"):
        enqueue(db, quota=1)
    assert db.one("SELECT COUNT(*) n FROM jobs")["n"] == 1


def test_failed_job_refunds_quota(db):
    key = enqueue(db, quota=1)
    db.claim()
    db.finish(key, "failed")
    assert enqueue(db, quota=1)


def test_queue_capacity_reserves_active_jobs(db):
    enqueue(db, limit=1)
    with pytest.raises(Rejected, match="queue_full"):
        enqueue(db, user=1, limit=1)


def test_request_cannot_be_used_by_another_user(db):
    request = db.request(1, "https://youtu.be/example", "youtube")
    with pytest.raises(Rejected, match="expired"):
        db.enqueue(2, 2, request, "auto", 50, 20, "cache")


def test_expired_selection(db):
    request = db.request(2, "https://youtu.be/example", "youtube")
    db.execute("UPDATE requests SET created=?", (time.time() - 3601,))
    with pytest.raises(Rejected, match="expired"):
        db.enqueue(2, 2, request, "auto", 50, 20, "cache")


def test_attempt_limit_includes_failed_requests(db):
    for _ in range(5):
        key = enqueue(db)
        db.claim()
        db.finish(key, "failed")
    with pytest.raises(Rejected, match="rate"):
        enqueue(db)


def test_unauthorized_cancellation_and_completion_race(db):
    key = enqueue(db)
    db.claim()
    assert db.cancel(key, 1) == 0
    assert db.cancel(key, 2) == 1
    db.finish(key, "success")
    assert db.one("SELECT status FROM jobs WHERE id=?", (key,))["status"] == "cancelled"


def test_restart_preserves_queue_and_does_not_replay_inflight(db):
    first = enqueue(db)
    db.claim()
    queued = enqueue(db, user=1)
    db.execute("INSERT INTO campaigns VALUES('c',1,1,1,'broadcast','running',?)", (time.time(),))
    db.execute("INSERT INTO deliveries VALUES('c',2,'sending')")
    db.recover()
    assert db.one("SELECT status FROM jobs WHERE id=?", (first,))["status"] == "interrupted"
    assert db.claim()["id"] == queued
    assert db.one("SELECT status FROM campaigns")["status"] == "paused"
    assert db.one("SELECT status FROM deliveries")["status"] == "unknown"


def test_cache_expiry_and_backup(db, tmp_path):
    db.cache_put("x", [{"file_id": "abc", "kind": "video"}])
    assert db.cache_get("x")[0]["file_id"] == "abc"
    db.execute("UPDATE cache SET created=?", (time.time() - 31 * 86400,))
    assert db.cache_get("x") is None
    path = tmp_path / "backup.sqlite3"
    db.backup(path)
    other = Database(path)
    assert other.user(2)["name"] == "User"
    other.close()
