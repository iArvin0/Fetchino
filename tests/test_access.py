import asyncio
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest

from fetchino.admin import Admin
from fetchino.bot import Fetchino


def update(uid=2, text="hello", data=None):
    msg = AsyncMock()
    msg.text = text
    msg.message_id = 20
    msg.chat_id = uid
    query = AsyncMock() if data is not None else None
    if query:
        query.data = data
    return NS(
        effective_user=NS(id=uid, full_name="Test"),
        effective_chat=NS(id=uid, type="private"),
        effective_message=msg,
        callback_query=query,
    )


@pytest.fixture
def app(config, bot):
    app = Fetchino(config)
    app.bot = bot
    app.admin = Admin(config, app.db, bot)
    app.db.touch(2, "Test", "en")
    yield app
    app.db.close()


def test_forged_admin_callback_denied(app):
    u = update(data="a:toggle:maintenance")
    asyncio.run(app.callback(u, None))
    assert app.db.setting("maintenance", False) is False
    assert "denied" in u.effective_message.reply_text.call_args.args[0].lower()


def test_roles_and_revoked_pending_action(config, db, bot):
    admin = Admin(config, db, bot)
    db.execute("INSERT INTO admins VALUES(2,'admin')")
    assert admin.permitted(2, "channels")
    assert not admin.permitted(2, "backup")
    assert not admin.permitted(2, "campaign_confirm")
    assert not admin.permitted(2, "role_add")
    admin.pending[2] = ("setting", "daily_quota", time.time() + 100)
    db.execute("DELETE FROM admins WHERE id=2")
    assert asyncio.run(admin.consume(update(text="999"))) is False
    assert db.setting("daily_quota") is None


def test_membership_all_any_and_telegram_errors(app, bot):
    app.db.execute("INSERT INTO channels VALUES(-1001,'One','https://t.me/one')")
    app.db.execute("INSERT INTO channels VALUES(-1002,'Two','https://t.me/two')")
    bot.get_chat_member.side_effect = [NS(status="member"), NS(status="left")]
    assert not asyncio.run(app.membership(2))
    app.db.set("join_mode", "any")
    bot.get_chat_member.side_effect = [NS(status="member"), NS(status="left")]
    assert asyncio.run(app.membership(2))
    app.db.set("join_mode", "all")
    bot.get_chat_member.side_effect = BadRequest("chat not found")
    assert not asyncio.run(app.membership(2))
    with pytest.raises(BadRequest):
        asyncio.run(app.membership(2, strict=True))
    assert asyncio.run(app.membership(1))  # owner exemption


def test_blocked_user_cannot_enqueue(app):
    app.db.execute("UPDATE users SET blocked=1 WHERE id=2")
    key = app.db.request(2, "https://youtu.be/test", "youtube")
    asyncio.run(app.callback(update(data=f"dl:{key}:auto"), None))
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0


def test_foreign_request_callback_cannot_enqueue(app):
    app.db.touch(3, "Other", "en")
    key = app.db.request(3, "https://youtu.be/test", "youtube")
    asyncio.run(app.callback(update(data=f"dl:{key}:auto"), None))
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0


def test_membership_rechecked_at_download_callback(app, bot):
    app.db.execute("INSERT INTO channels VALUES(-1001,'One','https://t.me/one')")
    bot.get_chat_member.return_value = NS(status="left")
    key = app.db.request(2, "https://youtu.be/test", "youtube")
    asyncio.run(app.callback(update(data=f"dl:{key}:auto"), None))
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0


def test_disabled_service_rechecked(app):
    key = app.db.request(2, "https://youtu.be/test", "youtube")
    app.db.set("service:youtube", False)
    asyncio.run(app.callback(update(data=f"dl:{key}:auto"), None))
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 0


def test_valid_callback_enqueues_and_attaches_status_message(app):
    key = app.db.request(2, "https://youtu.be/test", "youtube")
    asyncio.run(app.callback(update(data=f"dl:{key}:720"), None))
    job = app.db.one("SELECT * FROM jobs")
    assert job["status"] == "queued"
    assert job["message_id"] == 20
    assert job["mode"] == "720"


def test_privacy_redaction_keeps_abuse_prevention(app):
    req = app.db.request(2, "https://youtu.be/test", "youtube")
    key = app.db.enqueue(2, 2, req, "auto", 50, 20, "c")
    app.db.claim()
    app.db.finish(key, "success")
    asyncio.run(app.callback(update(data="delete_confirm"), None))
    assert app.db.user(2)["name"] == ""
    assert app.db.one("SELECT url FROM jobs")["url"] == ""
    assert app.db.one("SELECT COUNT(*) n FROM jobs")["n"] == 1


def test_broadcast_is_draft_until_confirmed(config, db, bot):
    admin = Admin(config, db, bot)
    admin.pending[1] = ("broadcast", "", time.time() + 100)
    asyncio.run(admin.consume(update(uid=1)))
    assert db.one("SELECT status FROM campaigns")["status"] == "draft"
    bot.copy_message.assert_not_awaited()


def test_broadcast_never_replays_completed_recipients(config, db, bot):
    admin = Admin(config, db, bot)
    db.execute("INSERT INTO campaigns VALUES('c',1,1,50,'broadcast','running',?)", (time.time(),))
    db.execute("INSERT INTO deliveries VALUES('c',1,'sent')")
    db.execute("INSERT INTO deliveries VALUES('c',2,'pending')")
    asyncio.run(admin.broadcast("c"))
    assert bot.copy_message.await_count == 1
    assert bot.copy_message.call_args.kwargs["chat_id"] == 2
    assert db.one("SELECT status FROM campaigns")["status"] == "done"
