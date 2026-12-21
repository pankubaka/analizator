"""Counter channels (members, online, boosts, YouTube subscribers) renamed every 10 minutes."""

import logging

import discord
import httpx
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import GameBot, is_admin, ok
from gamebot.feeds import resolve_youtube_channel, youtube_subscriber_count
from gamebot.utils import render_template

log = logging.getLogger(__name__)


class Stats(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.http = httpx.AsyncClient(timeout=15)
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()
        await self.http.aclose()

    async def update_guild(self, guild: discord.Guild) -> None:
        cfg = (await self.bot.config(guild)).stats
        if not cfg.enabled:
            return
        humans = [m for m in guild.members if not m.bot]
        values: list[tuple[int | None, str, int | None]] = [
            (cfg.members_channel_id, cfg.members_template, len(humans)),
            (cfg.online_channel_id, cfg.online_template, sum(1 for m in humans if m.status != discord.Status.offline)),
            (cfg.boosts_channel_id, cfg.boosts_template, guild.premium_subscription_count),
        ]
        if cfg.youtube_channel_id and cfg.youtube_source_channel:
            subs = await youtube_subscriber_count(
                self.http, self.bot.settings.youtube_api_key, cfg.youtube_source_channel
            )
            values.append((cfg.youtube_channel_id, cfg.youtube_template, subs))
        for channel_id, template, count in values:
            if not channel_id or count is None:
                continue
            channel = guild.get_channel(channel_id)
            name = render_template(template, count=f"{count:,}".replace(",", " "))[:100]
            if channel and channel.name != name:
                try:
                    await channel.edit(name=name, reason="Licznik statystyk")
                except discord.HTTPException:
                    log.warning("Cannot rename stats channel %s", channel_id)

    @tasks.loop(minutes=10)  # Discord allows 2 renames per channel per 10 minutes
    async def loop(self) -> None:
        for guild in self.bot.guilds:
            try:
                await self.update_guild(guild)
            except Exception:
                log.exception("Stats update failed for %s", guild.id)

    @loop.before_loop
    async def before_loop(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(
        name="statystyki-kanaly", description="Utwórz kanały z licznikami (członkowie, online, boosty, subskrypcje YT)"
    )
    @app_commands.describe(kanal_yt="Opcjonalnie: kanał YouTube do licznika subskrypcji (wymaga YOUTUBE_API_KEY)")
    @app_commands.guild_only()
    @is_admin()
    async def create(self, interaction: discord.Interaction, kanal_yt: str = "") -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        overwrites = {guild.default_role: discord.PermissionOverwrite(connect=False, view_channel=True)}
        category = await guild.create_category("📊 Statystyki", overwrites=overwrites, position=0)
        config = await self.bot.config(guild)
        s = config.stats
        s.enabled = True
        s.members_channel_id = (await guild.create_voice_channel("👥 Członkowie", category=category)).id
        s.online_channel_id = (await guild.create_voice_channel("🟢 Online", category=category)).id
        s.boosts_channel_id = (await guild.create_voice_channel("🚀 Boosty", category=category)).id
        note = ""
        if kanal_yt:
            yt_id = await resolve_youtube_channel(self.http, kanal_yt)
            if yt_id and self.bot.settings.youtube_api_key:
                s.youtube_source_channel = yt_id
                s.youtube_channel_id = (await guild.create_voice_channel("📺 Subskrypcje", category=category)).id
            else:
                note = "\nLicznik YouTube pominięty: brak YOUTUBE_API_KEY albo nie znalazłem kanału."
        await self.bot.db.save_config(guild.id, config)
        await self.update_guild(guild)
        await interaction.followup.send(embed=ok("Kanały statystyk utworzone. Odświeżają się co 10 minut." + note))


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Stats(bot))
