import asyncio
import time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest, TimedOut
from test_access import update

from fetchino.admin import Admin
from fetchino.db import Rejected
from fetchino.jobs import Jobs, trim_telegram, workspace_size


def test_cancel_after_partial_delivery_still_consumes_quota(db):
    request = db.request(2, "https://youtu.be/test", "youtube")
    key = db.enqueue(2, 2, request, "auto", 50, 1, "cache")
    db.claim()
    db.execute("UPDATE jobs SET sent=1 WHERE id=?", (key,))
    db.cancel(key, 2)
    assert db.quota_used(2) == 1
    with pytest.raises(Rejected, match="quota"):
        db.enqueue(2, 2, request, "auto", 50, 1, "cache")


def test_any_membership_accepts_confirmed_member_despite_other_channel_error(app, bot):
    app.db.execute("INSERT INTO channels VALUES(-1001,'One','https://t.me/one')")
    app.db.execute("INSERT INTO channels VALUES(-1002,'Two','https://t.me/two')")
    app.db.set("join_mode", "any")
    bot.get_chat_member.side_effect = [BadRequest("chat not found"), NS(status="member")]
    assert asyncio.run(app.membership(2, strict=True))


def test_soundcloud_menu_has_no_video_qualities(app):
    u = update(text="https://soundcloud.com/artist/track")
    asyncio.run(app.text(u, None))
    keyboard = u.effective_message.reply_text.call_args.kwargs["reply_markup"]
    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
    assert any(data.endswith(":auto") for data in callbacks)
    assert not any(data.endswith((":360", ":720", ":1080")) for data in callbacks)


def test_malformed_download_callback_is_ignored(app):
    asyncio.run(app.callback(update(data="dl:broken"), None))
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0


def test_maintenance_rejects_owner_download_before_queue(app):
    app.db.set("maintenance", True)
    assert not asyncio.run(app.allowed(update(uid=1), downloads=True))


def test_emoji_caption_respects_telegram_utf16_limit():
    result = trim_telegram("🐙" * 850 + "hello", 1024)
    assert len(result.encode("utf-16-le")) // 2 <= 1024
    assert not any(0xD800 <= ord(c) <= 0xDFFF for c in result)


def test_rejected_album_falls_back_without_losing_files(config, db, bot, tmp_path):
    request = db.request(2, "https://youtu.be/test", "youtube")
    db.enqueue(2, 2, request, "auto", 50, 20, "cache")
    row = db.claim()
    media = []
    for i in range(2):
        path = tmp_path / f"{i}.jpg"
        path.write_bytes(b"image")
        media.append({"path": str(path), "kind": "photo", "bytes": 5})
    bot.send_media_group.side_effect = BadRequest("PHOTO_INVALID_DIMENSIONS")
    bot.send_document.side_effect = [
        NS(document=NS(file_id="first")),
        NS(document=NS(file_id="second")),
    ]
    jobs = Jobs(config, db, bot, AsyncMock(return_value=True))
    result = asyncio.run(jobs.deliver(row, media))
    assert [item["file_id"] for item in result] == ["first", "second"]
    assert bot.send_media_group.await_count == 1
    assert bot.send_document.await_count == 2


def test_fragment_disappearing_during_scan_is_tolerated(tmp_path, monkeypatch):
    path = tmp_path / "fragment.part"
    path.write_bytes(b"x")
    original = Path.stat
    calls = 0

    def disappearing(self, *args, **kwargs):
        nonlocal calls
        if self == path:
            calls += 1
            if calls > 1:
                raise FileNotFoundError()
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", disappearing)
    assert workspace_size(tmp_path) == 0


def test_broadcast_timeout_is_unknown_not_failed(config, db, bot):
    admin = Admin(config, db, bot)
    db.execute("INSERT INTO campaigns VALUES('c',1,1,50,'broadcast','running',?)", (time.time(),))
    db.execute("INSERT INTO deliveries VALUES('c',2,'pending')")
    bot.copy_message.side_effect = TimedOut()
    asyncio.run(admin.broadcast("c"))
    assert db.one("SELECT status FROM deliveries")["status"] == "unknown"
    assert bot.copy_message.await_count == 1
