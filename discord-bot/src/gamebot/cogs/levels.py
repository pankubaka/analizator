"""Levels: XP for messages and voice time, rank cards, leaderboard, role rewards."""

import io
import random

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot import images
from gamebot.bot import GameBot, embed, is_admin, ok
from gamebot.utils import level_from_xp, now_ts, render_template


class Levels(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.voice_loop.start()

    async def cog_unload(self) -> None:
        self.voice_loop.cancel()

    async def add_xp(self, member: discord.Member, amount: int, channel: discord.abc.Messageable | None = None) -> None:
        db = self.bot.db
        row = await db.fetchone(
            "SELECT xp, level FROM levels WHERE guild_id=? AND user_id=?", (member.guild.id, member.id)
        )
        old_xp = row["xp"] if row else 0
        new_xp = max(0, old_xp + amount)
        level, _, _ = level_from_xp(new_xp)
        await db.execute(
            "INSERT INTO levels(guild_id, user_id, xp, level) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET xp=excluded.xp, level=excluded.level",
            (member.guild.id, member.id, new_xp, level),
        )
        old_level = row["level"] if row else 0
        if level != old_level:
            await self.apply_rewards(member, level)
        if level > old_level:
            await self.announce(member, level, channel)

    async def apply_rewards(self, member: discord.Member, level: int) -> None:
        cfg = (await self.bot.config(member.guild)).levels
        if not cfg.rewards:
            return
        earned = sorted((r for r in cfg.rewards if r.level <= level), key=lambda r: r.level)
        keep_ids = {r.role_id for r in earned} if cfg.stack_rewards else ({earned[-1].role_id} if earned else set())
        all_ids = {r.role_id for r in cfg.rewards}
        add = [r for rid in keep_ids if (r := member.guild.get_role(rid)) and r not in member.roles]
        remove = [r for r in member.roles if r.id in all_ids - keep_ids]
        try:
            if add:
                await member.add_roles(*add, reason=f"Nagroda za poziom {level}")
            if remove:
                await member.remove_roles(*remove, reason="Zmiana nagrody za poziom")
        except discord.HTTPException:
            pass

    async def announce(self, member: discord.Member, level: int, channel: discord.abc.Messageable | None) -> None:
        cfg = (await self.bot.config(member.guild)).levels
        target = member.guild.get_channel(cfg.announce_channel_id) if cfg.announce_channel_id else channel
        if target is None:
            return
        try:
            await target.send(
                render_template(cfg.announce_message, user=member.mention, name=member.display_name, level=level)
            )  # type: ignore[union-attr]
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not isinstance(message.author, discord.Member):
            return
        cfg = (await self.bot.config(message.guild)).levels
        if not cfg.enabled or message.channel.id in cfg.no_xp_channel_ids:
            return
        db = self.bot.db
        last = await db.fetchval(
            "SELECT last_xp_at FROM levels WHERE guild_id=? AND user_id=?", (message.guild.id, message.author.id), 0
        )
        now = now_ts()
        await db.execute(
            "INSERT INTO levels(guild_id, user_id, messages) VALUES (?, ?, 1) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET messages = messages + 1",
            (message.guild.id, message.author.id),
        )
        if now - last < cfg.cooldown_seconds:
            return
        await db.execute(
            "UPDATE levels SET last_xp_at=? WHERE guild_id=? AND user_id=?", (now, message.guild.id, message.author.id)
        )
        await self.add_xp(message.author, random.randint(cfg.xp_min, max(cfg.xp_min, cfg.xp_max)), message.channel)

    @tasks.loop(minutes=1)
    async def voice_loop(self) -> None:
        for guild in self.bot.guilds:
            cfg = (await self.bot.config(guild)).levels
            if not cfg.enabled or cfg.voice_xp_per_minute <= 0:
                continue
            for channel in guild.voice_channels:
                if guild.afk_channel and channel.id == guild.afk_channel.id:
                    continue
                humans = [m for m in channel.members if not m.bot]
                if len(humans) < 2:  # no XP for sitting alone
                    continue
                for member in humans:
                    if member.voice and (member.voice.self_deaf or member.voice.deaf):
                        continue
                    await self.bot.db.execute(
                        "INSERT INTO levels(guild_id, user_id, voice_minutes) VALUES (?, ?, 1) "
                        "ON CONFLICT(guild_id, user_id) DO UPDATE SET voice_minutes = voice_minutes + 1",
                        (guild.id, member.id),
                    )
                    await self.add_xp(member, cfg.voice_xp_per_minute)

    @voice_loop.before_loop
    async def before_voice(self) -> None:
        await self.bot.wait_until_ready()

    async def _rank_of(self, guild_id: int, user_id: int) -> tuple[int, int]:
        xp = await self.bot.db.fetchval("SELECT xp FROM levels WHERE guild_id=? AND user_id=?", (guild_id, user_id), 0)
        higher = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM levels WHERE guild_id=? AND xp > ?", (guild_id, xp), 0
        )
        return xp, higher + 1

    @app_commands.command(name="poziom", description="Twój poziom i XP (albo innej osoby)")
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, uzytkownik: discord.Member | None = None) -> None:
        member = uzytkownik or interaction.user
        assert isinstance(member, discord.Member)
        await interaction.response.defer()
        xp, position = await self._rank_of(interaction.guild_id, member.id)
        level, xp_in, needed = level_from_xp(xp)
        avatar = await member.display_avatar.replace(size=256, format="png").read()
        card = images.rank_card(member.display_name, avatar, level, xp_in, needed, position, xp)
        await interaction.followup.send(file=discord.File(io.BytesIO(card), "poziom.png"))

    @app_commands.command(name="ranking", description="Ranking aktywności serwera")
    @app_commands.choices(
        typ=[
            app_commands.Choice(name="XP", value="xp"),
            app_commands.Choice(name="wiadomości", value="messages"),
            app_commands.Choice(name="czas na głosowych", value="voice_minutes"),
        ]
    )
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction, typ: app_commands.Choice[str] | None = None) -> None:
        column = typ.value if typ else "xp"
        rows = await self.bot.db.fetchall(
            f"SELECT user_id, xp, level, messages, voice_minutes FROM levels WHERE guild_id=? ORDER BY {column} DESC LIMIT 15",  # noqa: S608 - column from fixed choices
            (interaction.guild_id,),
        )
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, r in enumerate(rows):
            prefix = medals[i] if i < 3 else f"`{i + 1}.`"
            if column == "xp":
                value = f"poziom {r['level']} • {r['xp']} XP"
            elif column == "messages":
                value = f"{r['messages']} wiadomości"
            else:
                value = f"{r['voice_minutes'] // 60} h {r['voice_minutes'] % 60} min"
            lines.append(f"{prefix} <@{r['user_id']}> — {value}")
        await interaction.response.send_message(embed=embed("🏆 Ranking", "\n".join(lines) or "Pusto. Piszcie więcej!"))

    xp_group = app_commands.Group(name="xp", description="Zarządzanie XP", guild_only=True)

    @xp_group.command(name="dodaj", description="Dodaj (lub odejmij) XP")
    @is_admin()
    async def xp_add(self, interaction: discord.Interaction, uzytkownik: discord.Member, ilosc: int) -> None:
        await self.add_xp(uzytkownik, ilosc)
        await interaction.response.send_message(
            embed=ok(f"Zmieniono XP {uzytkownik.mention} o {ilosc}."), ephemeral=True
        )

    @xp_group.command(name="ustaw", description="Ustaw dokładną liczbę XP")
    @is_admin()
    async def xp_set(
        self, interaction: discord.Interaction, uzytkownik: discord.Member, xp: app_commands.Range[int, 0]
    ) -> None:
        current, _ = await self._rank_of(interaction.guild_id, uzytkownik.id)
        await self.add_xp(uzytkownik, xp - current)
        await interaction.response.send_message(embed=ok(f"{uzytkownik.mention} ma teraz {xp} XP."), ephemeral=True)

    @xp_group.command(name="nagroda", description="Rola za osiągnięcie poziomu")
    @is_admin()
    async def xp_reward(
        self, interaction: discord.Interaction, poziom: app_commands.Range[int, 1, 500], rola: discord.Role
    ) -> None:
        from gamebot.guild_config import LevelReward

        config = await self.bot.config(interaction.guild_id)
        config.levels.rewards = [r for r in config.levels.rewards if r.level != poziom] + [
            LevelReward(level=poziom, role_id=rola.id)
        ]
        await self.bot.db.save_config(interaction.guild_id, config)
        await interaction.response.send_message(embed=ok(f"Poziom {poziom} → {rola.mention}"), ephemeral=True)

    @xp_group.command(name="reset", description="Wyzeruj XP osoby")
    @is_admin()
    async def xp_reset(self, interaction: discord.Interaction, uzytkownik: discord.Member) -> None:
        await self.bot.db.execute(
            "DELETE FROM levels WHERE guild_id=? AND user_id=?", (interaction.guild_id, uzytkownik.id)
        )
        await interaction.response.send_message(embed=ok(f"Wyzerowano XP {uzytkownik.mention}."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Levels(bot))
