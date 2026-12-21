"""Entry point: runs the Discord bot and the web panel in one process."""

import asyncio
import logging
import sys

from gamebot.bot import GameBot
from gamebot.config import get_settings
from gamebot.db import Database


async def run() -> None:
    settings = get_settings()
    if not settings.discord_token:
        sys.exit("Brak DISCORD_TOKEN w pliku .env. Zobacz README.md, sekcja 'Założenie aplikacji bota'.")

    if settings.web_enabled and settings.session_secret == "change-me":
        sys.exit("Ustaw SESSION_SECRET w .env (długi losowy ciąg), inaczej panel WWW nie jest bezpieczny.")

    db = Database(settings.db_path)
    await db.connect()
    bot = GameBot(settings, db)

    tasks = [asyncio.create_task(bot.start(settings.discord_token), name="discord")]
    if settings.web_enabled:
        import uvicorn

        from gamebot.web.app import create_app

        app = create_app(settings, db, bot)
        server = uvicorn.Server(uvicorn.Config(app, host=settings.web_host, port=settings.web_port, log_level="info"))
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        tasks.append(asyncio.create_task(server.serve(), name="web"))

    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await bot.close()
        await db.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("discord.http").setLevel(logging.WARNING)
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
