"""New YouTube videos and Twitch go-live announcements."""

import logging
import time

import discord
import httpx
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import GameBot, embed, err, is_admin, ok
from gamebot.feeds import TwitchClient, fetch_youtube_videos, resolve_youtube_channel
from gamebot.guild_config import TwitchFeed, YouTubeFeed
from gamebot.utils import render_template

log = logging.getLogger(__name__)


class Notifications(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.http = httpx.AsyncClient(timeout=20)
        self.twitch = TwitchClient(bot.settings.twitch_client_id, bot.settings.twitch_client_secret)
        self.poll.change_interval(seconds=max(60, bot.settings.feed_poll_interval))
        self.poll.start()

    async def cog_unload(self) -> None:
        self.poll.cancel()
        await self.http.aclose()

    async def _send(self, channel_id: int, content: str, e: discord.Embed, ping_role_id: int | None) -> None:
        channel = self.bot.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel | discord.NewsChannel | discord.Thread):
            return
        if ping_role_id:
            content = f"<@&{ping_role_id}> {content}"
        try:
            message = await channel.send(content, embed=e)
            if isinstance(channel, discord.TextChannel) and channel.is_news():
                await message.publish()
        except discord.HTTPException:
            log.warning("Cannot post notification to %s", channel_id)

    async def check_youtube(self, guild: discord.Guild, feed: YouTubeFeed) -> None:
        key = f"yt:{guild.id}:{feed.channel_id}:{feed.discord_channel_id}"
        videos = await fetch_youtube_videos(self.http, feed.channel_id)
        seen: list[str] | None = await self.bot.db.kv_get(key)
        if seen is None:  # first run: remember current videos, don't spam the channel
            await self.bot.db.kv_set(key, [v.id for v in videos])
            return
        new = [v for v in videos if v.id not in seen]
        for video in reversed(new):  # oldest first
            text = render_template(feed.message, title=video.title, url=video.url, author=video.author)
            e = embed(video.title)
            e.url = video.url
            e.set_author(name=video.author)
            if video.thumbnail:
                e.set_image(url=video.thumbnail)
            await self._send(feed.discord_channel_id, text, e, feed.ping_role_id)
        if new:
            await self.bot.db.kv_set(key, ([v.id for v in new] + seen)[:50])

    async def check_twitch(self, guild: discord.Guild, feeds: list[TwitchFeed]) -> None:
        if not self.twitch.configured or not feeds:
            return
        live = await self.twitch.live_streams(self.http, [f.login.lower() for f in feeds])
        for feed in feeds:
            key = f"tw:{guild.id}:{feed.login.lower()}:{feed.discord_channel_id}"
            last_stream = await self.bot.db.kv_get(key)
            stream = live.get(feed.login.lower())
            if stream and stream.id != last_stream:
                await self.bot.db.kv_set(key, stream.id)
                url = f"https://twitch.tv/{stream.login}"
                text = render_template(feed.message, name=stream.name, title=stream.title, game=stream.game, url=url)
                e = embed(stream.title)
                e.url = url
                e.set_author(name=f"{stream.name} na żywo")
                e.add_field(name="Gra", value=stream.game or "—")
                e.set_image(url=f"{stream.thumbnail}?t={int(time.time())}")
                await self._send(feed.discord_channel_id, text, e, feed.ping_role_id)

    @tasks.loop(seconds=300)
    async def poll(self) -> None:
        for guild in self.bot.guilds:
            cfg = (await self.bot.config(guild)).notifications
            for feed in cfg.youtube:
                try:
                    await self.check_youtube(guild, feed)
                except Exception:
                    log.exception("YouTube feed %s failed", feed.channel_id)
            try:
                await self.check_twitch(guild, cfg.twitch)
            except Exception:
                log.exception("Twitch check failed")

    @poll.before_loop
    async def before_poll(self) -> None:
        await self.bot.wait_until_ready()

    group = app_commands.Group(name="powiadomienia", description="Powiadomienia o filmach i streamach", guild_only=True)

    @group.command(name="youtube", description="Ogłaszaj nowe filmy z kanału YouTube")
    @app_commands.describe(kanal_yt="Link, @nazwa albo ID kanału (UC…)", kanal="Gdzie ogłaszać", rola="Kogo pingować")
    @is_admin()
    async def add_youtube(
        self,
        interaction: discord.Interaction,
        kanal_yt: str,
        kanal: discord.TextChannel,
        rola: discord.Role | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        channel_id = await resolve_youtube_channel(self.http, kanal_yt)
        if not channel_id:
            await interaction.followup.send(
                embed=err("Nie znalazłem tego kanału YouTube. Podaj link do kanału lub ID (UC…).")
            )
            return
        try:
            videos = await fetch_youtube_videos(self.http, channel_id)
        except httpx.HTTPError:
            await interaction.followup.send(embed=err("YouTube nie zwrócił listy filmów dla tego kanału."))
            return
        config = await self.bot.config(interaction.guild_id)
        config.notifications.youtube = [
            f
            for f in config.notifications.youtube
            if not (f.channel_id == channel_id and f.discord_channel_id == kanal.id)
        ] + [YouTubeFeed(channel_id=channel_id, discord_channel_id=kanal.id, ping_role_id=rola.id if rola else None)]
        await self.bot.db.save_config(interaction.guild_id, config)
        await self.bot.db.kv_set(f"yt:{interaction.guild_id}:{channel_id}:{kanal.id}", [v.id for v in videos])
        author = videos[0].author if videos else channel_id
        await interaction.followup.send(embed=ok(f"Nowe filmy z **{author}** będą ogłaszane na {kanal.mention}."))

    @group.command(name="twitch", description="Ogłaszaj start streamu na Twitchu")
    @is_admin()
    async def add_twitch(
        self, interaction: discord.Interaction, login: str, kanal: discord.TextChannel, rola: discord.Role | None = None
    ) -> None:
        if not self.twitch.configured:
            await interaction.response.send_message(
                embed=err("Brak TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET w .env (instrukcja w README)."), ephemeral=True
            )
            return
        login = login.strip().lower().rsplit("/", 1)[-1]
        config = await self.bot.config(interaction.guild_id)
        config.notifications.twitch = [
            f for f in config.notifications.twitch if not (f.login == login and f.discord_channel_id == kanal.id)
        ] + [TwitchFeed(login=login, discord_channel_id=kanal.id, ping_role_id=rola.id if rola else None)]
        await self.bot.db.save_config(interaction.guild_id, config)
        await interaction.response.send_message(
            embed=ok(f"Streamy **{login}** będą ogłaszane na {kanal.mention}."), ephemeral=True
        )

    @group.command(name="lista", description="Pokaż skonfigurowane powiadomienia")
    @is_admin()
    async def list_feeds(self, interaction: discord.Interaction) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).notifications
        lines = [f"📺 `{f.channel_id}` → <#{f.discord_channel_id}>" for f in cfg.youtube]
        lines += [f"🟣 `{f.login}` → <#{f.discord_channel_id}>" for f in cfg.twitch]
        await interaction.response.send_message(
            embed=embed("Powiadomienia", "\n".join(lines) or "Brak."), ephemeral=True
        )

    @group.command(name="usun", description="Usuń powiadomienie (ID kanału YT albo login Twitch)")
    @is_admin()
    async def remove_feed(self, interaction: discord.Interaction, zrodlo: str) -> None:
        config = await self.bot.config(interaction.guild_id)
        n = len(config.notifications.youtube) + len(config.notifications.twitch)
        config.notifications.youtube = [f for f in config.notifications.youtube if f.channel_id != zrodlo.strip()]
        config.notifications.twitch = [f for f in config.notifications.twitch if f.login != zrodlo.strip().lower()]
        removed = n - len(config.notifications.youtube) - len(config.notifications.twitch)
        await self.bot.db.save_config(interaction.guild_id, config)
        await interaction.response.send_message(embed=ok(f"Usunięto {removed} powiadomień."), ephemeral=True)

    @group.command(name="test", description="Wyślij ostatni film z każdego kanału YT, by sprawdzić wygląd")
    @is_admin()
    async def test(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        cfg = (await self.bot.config(interaction.guild_id)).notifications
        for feed in cfg.youtube:
            videos = await fetch_youtube_videos(self.http, feed.channel_id)
            if videos:
                v = videos[0]
                e = embed(v.title)
                e.url = v.url
                e.set_author(name=v.author)
                if v.thumbnail:
                    e.set_image(url=v.thumbnail)
                await self._send(
                    feed.discord_channel_id,
                    "🧪 Test: " + render_template(feed.message, title=v.title, url=v.url, author=v.author),
                    e,
                    None,
                )
        await interaction.followup.send(embed=ok("Wysłano testowe powiadomienia."))


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Notifications(bot))
