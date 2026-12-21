import pytest

from gamebot.config import Settings
from gamebot.db import Database


@pytest.fixture
async def db(tmp_path):
    database = Database(tmp_path / "test.db")
    await database.connect()
    yield database
    await database.close()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        discord_token="x",
        data_dir=tmp_path,
        session_secret="test-secret-123",
        web_enabled=False,
    )
