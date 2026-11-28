import asyncio
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from telegram import InputFile
from test_access import update

from fetchino.admin import Admin
from fetchino.bot import Fetchino
from fetchino.config import Config
from fetchino.jobs import Jobs


def test_local_application_routes_to_private_server_without_proxy(config, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://bad-proxy.invalid:8080")
    monkeypatch.setenv("TELEGRAM_PROXY", "http://bad-proxy.invalid:8080")
    instance = Fetchino(replace(config, local_api=True, api_url="http://telegram-api:8081"))
    application = instance.application()
    assert application.bot.local_mode is True
    assert application.bot.base_url == "http://telegram-api:8081/bot" + config.token
    assert application.bot.base_file_url == "http://telegram-api:8081/file/bot" + config.token
    assert application.bot.request._client._trust_env is False
    assert application.bot._request[0]._client._trust_env is False
    instance.db.close()


def test_local_defaults_and_cloud_size_validation(tmp_path, monkeypatch):
    monkeypatch.setattr("fetchino.config.load_dotenv", lambda: None)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOT_TOKEN", "123456:FAKE")
    monkeypatch.setenv("OWNER_IDS", "1")
    monkeypatch.setenv("BOT_API_MODE", "local")
    for key in ("MAX_FILE_MB", "MAX_WORKSPACE_MB", "DOWNLOAD_TIMEOUT", "BOT_API_URL"):
        monkeypatch.delenv(key, raising=False)
    config = Config.load()
    assert config.max_file_mb == 1900
    assert config.workspace_mb == 6000
    assert config.timeout == 3600
    monkeypatch.setenv("MAX_FILE_MB", "1900")
    monkeypatch.setenv("BOT_API_MODE", "cloud")
    with pytest.raises(ValueError, match="MAX_FILE_MB"):
        Config.load()


def test_local_admin_can_raise_limit_above_49(config, db, bot):
    import time

    admin = Admin(replace(config, local_api=True), db, bot)
    admin.pending[1] = ("setting", "max_file_mb", time.time() + 100)
    asyncio.run(admin.consume(update(uid=1, text="1900")))
    assert db.setting("max_file_mb") == 1900


def test_large_file_is_streamed_without_loading_into_ram(config, db, bot, tmp_path):
    req = db.request(2, "https://youtu.be/example", "youtube")
    db.enqueue(2, 2, req, "audio", 50, 20, "x")
    row = db.claim()
    path = tmp_path / "large.mp3"
    # Sparse file is enough to verify the upload interface, without a real upload.
    with path.open("wb") as stream:
        stream.truncate(70 * 1024 * 1024)

    async def send_audio(**kwargs):
        source = kwargs["audio"]
        assert isinstance(source, InputFile)
        assert hasattr(source.input_file_content, "read")
        assert not source.input_file_content.closed
        assert kwargs["write_timeout"] == 3600
        return NS(audio=NS(file_id="large-audio"))

    bot.send_audio.side_effect = send_audio
    jobs = Jobs(
        replace(config, local_api=True, max_file_mb=1900), db, bot, AsyncMock(return_value=True)
    )
    result = asyncio.run(
        jobs.deliver(row, [{"path": str(path), "kind": "audio", "bytes": path.stat().st_size}])
    )
    assert result[0]["file_id"] == "large-audio"


def test_api_mode_migration_replaces_old_size_limit(config, db, bot, monkeypatch):
    instance = Fetchino(replace(config, local_api=True, max_file_mb=1900))
    instance.db.set("max_file_mb", 49)
    instance.db.set("api_mode", "cloud")
    monkeypatch.setattr(Jobs, "start", AsyncMock())
    asyncio.run(instance.post_init(NS(bot=bot)))
    assert instance.db.setting("max_file_mb") == 1900
    assert instance.db.setting("api_mode") == "local"
    instance.db.set("max_file_mb", 500)
    asyncio.run(instance.post_init(NS(bot=bot)))
    assert instance.db.setting("max_file_mb") == 500
    instance.db.close()
