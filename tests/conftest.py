from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from fetchino.admin import Admin
from fetchino.bot import Fetchino
from fetchino.config import Config
from fetchino.db import Database


@pytest.fixture
def app(config, bot):
    instance = Fetchino(config)
    instance.bot = bot
    instance.admin = Admin(config, instance.db, bot)
    instance.db.touch(2, "Test", "en")
    yield instance
    instance.db.close()


@pytest.fixture
def config(tmp_path):
    return Config("123456:TEST_TOKEN_NOT_REAL", frozenset({1}), tmp_path, language="en")


@pytest.fixture
def db(tmp_path):
    store = Database(tmp_path / "test.sqlite3")
    store.touch(1, "Owner", "en")
    store.touch(2, "User", "en")
    yield store
    store.close()


@pytest.fixture
def bot():
    value = AsyncMock()
    value.id = 123
    value.send_message.return_value = SimpleNamespace(message_id=99)
    return value
