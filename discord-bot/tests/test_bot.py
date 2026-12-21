import discord

from gamebot.bot import EXTENSIONS, GameBot


async def test_all_extensions_load_and_commands_are_valid(settings, db):
    bot = GameBot(settings, db)
    for ext in EXTENSIONS:
        await bot.load_extension(ext)
    commands = bot.tree.get_commands()
    assert len(commands) <= 100  # Discord limit for global slash commands
    for command in bot.tree.walk_commands():
        payload = command.to_dict(bot.tree)  # validates names, descriptions, option ordering
        assert 1 <= len(payload["description"]) <= 100
    names = [c.name for c in commands]
    assert len(names) == len(set(names))
    assert {"nintendo", "ban", "graj", "konfiguracja", "ticket"} <= set(names)
    for ext in EXTENSIONS:
        await bot.unload_extension(ext)
    await bot.nintendo.close()
    assert isinstance(bot.intents, discord.Intents)
