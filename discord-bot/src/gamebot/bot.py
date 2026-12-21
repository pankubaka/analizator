"""Bot class, permission checks and shared embed helpers."""

import logging

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.config import Settings
from gamebot.crypto import TokenCipher
from gamebot.db import Database
from gamebot.guild_config import GuildConfig
from gamebot.nintendo_service import NintendoService

log = logging.getLogger("gamebot")

COLOR_OK = discord.Color.from_str("#2ecc71")
COLOR_INFO = discord.Color.from_str("#e60012")  # Nintendo red
COLOR_WARN = discord.Color.from_str("#f1c40f")
COLOR_ERR = discord.Color.from_str("#e74c3c")

EXTENSIONS = [
    "gamebot.cogs.admin",
    "gamebot.cogs.moderation",
    "gamebot.cogs.automod",
    "gamebot.cogs.logs",
    "gamebot.cogs.welcome",
    "gamebot.cogs.roles",
    "gamebot.cogs.tickets",
    "gamebot.cogs.levels",
    "gamebot.cogs.economy",
    "gamebot.cogs.fun",
    "gamebot.cogs.giveaways",
    "gamebot.cogs.polls",
    "gamebot.cogs.music",
    "gamebot.cogs.notifications",
    "gamebot.cogs.stats",
    "gamebot.cogs.reminders",
    "gamebot.cogs.events",
    "gamebot.cogs.ai",
    "gamebot.cogs.nintendo",
]


def embed(title: str | None = None, description: str | None = None, color=COLOR_INFO) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=color)


def ok(text: str) -> discord.Embed:
    return embed(description=f"✅ {text}", color=COLOR_OK)


def err(text: str) -> discord.Embed:
    return embed(description=f"❌ {text}", color=COLOR_ERR)


class GameBot(commands.Bot):
    def __init__(self, settings: Settings, db: Database):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.presences = True  # online counter in stats channels
        intents.voice_states = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=True, users=True),
            activity=discord.Game("/pomoc"),
        )
        self.settings = settings
        self.db = db
        self.nintendo = NintendoService(
            db, TokenCipher(settings.encryption_key, settings.session_secret), settings.data_dir / "covers"
        )
        self.tree.on_error = self.on_app_command_error

    async def setup_hook(self) -> None:
        for ext in EXTENSIONS:
            try:
                await self.load_extension(ext)
            except Exception:
                log.exception("Failed to load extension %s", ext)
        if self.settings.dev_guild_id:
            guild = discord.Object(id=self.settings.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        log.info("Slash commands synced")

    async def close(self) -> None:
        await self.nintendo.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info("Logged in as %s (%s) in %d guilds", self.user, self.user and self.user.id, len(self.guilds))

    async def config(self, guild: discord.abc.Snowflake | int) -> GuildConfig:
        guild_id = guild if isinstance(guild, int) else guild.id
        return await self.db.get_config(guild_id)

    async def send_log(self, guild: discord.Guild, category: str, log_embed: discord.Embed) -> None:
        """Post to the configured log channel if the category is enabled."""
        cfg = (await self.config(guild)).logs
        if not cfg.channel_id or not getattr(cfg, category, True):
            return
        channel = guild.get_channel(cfg.channel_id)
        if isinstance(channel, discord.TextChannel):
            try:
                await channel.send(embed=log_embed)
            except discord.HTTPException:
                log.warning("Cannot send log to channel %s in %s", cfg.channel_id, guild.id)

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.CheckFailure):
            message = str(error) or "Nie masz uprawnień do tej komendy."
        elif isinstance(error, app_commands.CommandOnCooldown):
            message = f"Zwolnij! Spróbuj ponownie za {error.retry_after:.0f} s."
        elif isinstance(error, app_commands.BotMissingPermissions):
            message = "Bot nie ma wymaganych uprawnień: " + ", ".join(error.missing_permissions)
        else:
            log.exception("Command error", exc_info=error)
            message = "Coś poszło nie tak. Spróbuj ponownie za chwilę."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=err(message), ephemeral=True)
            else:
                await interaction.response.send_message(embed=err(message), ephemeral=True)
        except discord.HTTPException:
            pass


# Permission checks -------------------------------------------------------------


def _has_named_role(member: discord.Member, name_or_id: str) -> bool:
    if not name_or_id:
        return False
    wanted = name_or_id.strip().lower()
    return any(role.name.lower() == wanted or str(role.id) == wanted for role in member.roles)


async def member_is_admin(bot: GameBot, member: discord.Member) -> bool:
    if member.guild_permissions.administrator or member.id == member.guild.owner_id:
        return True
    cfg = await bot.config(member.guild)
    return _has_named_role(member, cfg.general.admin_role)


async def member_is_mod(bot: GameBot, member: discord.Member) -> bool:
    if await member_is_admin(bot, member):
        return True
    cfg = await bot.config(member.guild)
    return _has_named_role(member, cfg.general.moderator_role) or member.guild_permissions.moderate_members


def is_admin():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not isinstance(interaction.user, discord.Member):
            raise app_commands.CheckFailure("Ta komenda działa tylko na serwerze.")
        if await member_is_admin(interaction.client, interaction.user):  # type: ignore[arg-type]
            return True
        raise app_commands.CheckFailure("Tylko administracja (rola **admin**) może użyć tej komendy.")

    return app_commands.check(predicate)


def is_mod():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not isinstance(interaction.user, discord.Member):
            raise app_commands.CheckFailure("Ta komenda działa tylko na serwerze.")
        if await member_is_mod(interaction.client, interaction.user):  # type: ignore[arg-type]
            return True
        raise app_commands.CheckFailure("Tylko moderacja może użyć tej komendy.")

    return app_commands.check(predicate)
