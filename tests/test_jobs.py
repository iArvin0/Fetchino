import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from telegram.error import BadRequest, TimedOut

from fetchino.jobs import Jobs, cache_key, telegram_call


def make_job(db):
    req = db.request(2, "https://youtu.be/test", "youtube")
    key = db.enqueue(2, 2, req, "auto", 50, 20, cache_key("https://youtu.be/test", "auto", 49, 10))
    return key, db.claim()


def test_cache_key_respects_quality_and_limits():
    base = cache_key("https://youtu.be/x", "720", 49, 10)
    assert base != cache_key("https://youtu.be/x", "1080", 49, 10)
    assert base != cache_key("https://youtu.be/x", "720", 20, 10)
    assert base != cache_key("https://youtu.be/x", "720", 49, 2)


def test_telegram_reclassifies_document_as_photo(config, db, bot, tmp_path):
    key, row = make_job(db)
    cover = tmp_path / "cover.webp"
    cover.write_bytes(b"image")
    bot.send_document.return_value = NS(document=None, photo=[NS(file_id="actual-photo")])
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    saved = asyncio.run(jobs.deliver(row, [{"path": str(cover), "kind": "document", "bytes": 5}]))
    assert saved[0]["kind"] == "photo"
    assert saved[0]["file_id"] == "actual-photo"
    assert db.one("SELECT sent FROM jobs WHERE id=?", (key,))["sent"] == 1


def test_album_delivery_and_cache_metadata(config, db, bot, tmp_path):
    key, row = make_job(db)
    one, two = tmp_path / "1.jpg", tmp_path / "2.mp4"
    one.write_bytes(b"image")
    two.write_bytes(b"video")
    media = [
        {"path": str(one), "kind": "photo", "bytes": 5, "caption": "hello"},
        {"path": str(two), "kind": "video", "bytes": 5, "caption": "hello"},
    ]
    bot.send_media_group.return_value = [
        NS(photo=[NS(file_id="photo")]),
        NS(video=NS(file_id="video")),
    ]
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    saved = asyncio.run(jobs.deliver(row, media))
    assert [m["file_id"] for m in saved] == ["photo", "video"]
    assert not any("path" in m for m in saved)
    assert db.one("SELECT sent,bytes FROM jobs WHERE id=?", (key,)) == {"sent": 2, "bytes": 10}


def test_cancelled_job_does_not_deliver(config, db, bot):
    key, row = make_job(db)
    db.cancel(key, 2)
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    assert asyncio.run(jobs.deliver(row, [{"kind": "video", "file_id": "abc"}])) == []
    bot.send_video.assert_not_awaited()


def test_cached_job_checks_membership_and_avoids_downloader(config, db, bot):
    key, row = make_job(db)
    db.cache_put(row["cache_key"], [{"kind": "video", "file_id": "abc", "bytes": 10}])
    bot.send_message.return_value = NS(message_id=8)
    bot.send_video.return_value = NS(video=NS(file_id="abc"))
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    jobs.download = AsyncMock()
    asyncio.run(jobs.process(row))
    jobs.download.assert_not_awaited()
    assert db.one("SELECT status FROM jobs WHERE id=?", (key,))["status"] == "success"


def test_membership_failure_blocks_cached_delivery(config, db, bot):
    key, row = make_job(db)
    db.cache_put(row["cache_key"], [{"kind": "video", "file_id": "abc"}])
    jobs = Jobs(config, db, bot, AsyncMock(return_value=False))
    asyncio.run(jobs.process(row))
    bot.send_video.assert_not_awaited()
    assert db.one("SELECT error FROM jobs WHERE id=?", (key,))["error"] == "membership"


def test_ambiguous_send_timeout_is_not_retried():
    call = AsyncMock(side_effect=TimedOut())
    import pytest

    with pytest.raises(TimedOut):
        asyncio.run(telegram_call(call, chat_id=2))
    assert call.await_count == 1


def test_invalid_photo_falls_back_to_document(config, db, bot, tmp_path):
    _, row = make_job(db)
    image = tmp_path / "invalid.jpg"
    image.write_bytes(b"file")
    bot.send_photo.side_effect = BadRequest("PHOTO_INVALID_DIMENSIONS")
    bot.send_document.return_value = NS(document=NS(file_id="doc"))
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    saved = asyncio.run(jobs.deliver(row, [{"kind": "photo", "path": str(image), "bytes": 4}]))
    assert saved[0]["kind"] == "document"
