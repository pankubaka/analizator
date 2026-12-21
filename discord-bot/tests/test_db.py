from gamebot.cogs.economy import add_balance, get_balance, try_spend
from gamebot.guild_config import GuildConfig


async def test_config_roundtrip(db):
    config = await db.get_config(1)
    assert config == GuildConfig()
    config.welcome.channel_id = 42
    await db.save_config(1, config)
    db._config_cache.clear()
    assert (await db.get_config(1)).welcome.channel_id == 42


async def test_kv(db):
    assert await db.kv_get("x", "default") == "default"
    await db.kv_set("x", [1, 2])
    assert await db.kv_get("x") == [1, 2]


async def test_economy(db):
    assert await get_balance(db, 1, 2) == 0
    assert await add_balance(db, 1, 2, 100) == 100
    assert await try_spend(db, 1, 2, 60)
    assert not await try_spend(db, 1, 2, 60)
    assert await get_balance(db, 1, 2) == 40
    assert await add_balance(db, 1, 2, -1000) == 0
