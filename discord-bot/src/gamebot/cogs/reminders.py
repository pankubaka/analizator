"""Personal reminders that survive restarts."""

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import GameBot, embed, err, ok
from gamebot.utils import format_duration, now_ts, parse_duration

MAX_PER_USER = 25


class Reminders(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    @tasks.loop(seconds=15)
    async def loop(self) -> None:
        rows = await self.bot.db.fetchall("SELECT * FROM reminders WHERE due_at <= ?", (now_ts(),))
        for row in rows:
            await self.bot.db.execute("DELETE FROM reminders WHERE id=?", (row["id"],))
            text = f"⏰ <@{row['user_id']}>, przypominam: **{row['text']}**"
            channel = self.bot.get_channel(row["channel_id"])
            try:
                if isinstance(channel, discord.abc.Messageable):
                    await channel.send(text, allowed_mentions=discord.AllowedMentions(users=True))
                else:
                    user = await self.bot.fetch_user(row["user_id"])
                    await user.send(text)
            except discord.HTTPException:
                pass

    @loop.before_loop
    async def before_loop(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="przypomnij", description="Ustaw przypomnienie")
    @app_commands.describe(
        za="Za ile, np. 10m, 2h, 1d", tresc="O czym przypomnieć", prywatnie="Wyślij w wiadomości prywatnej"
    )
    async def remind(self, interaction: discord.Interaction, za: str, tresc: str, prywatnie: bool = False) -> None:
        seconds = parse_duration(za)
        if not seconds or seconds > 365 * 86400:
            await interaction.response.send_message(
                embed=err("Podaj czas, np. `15m`, `2h`, `3d` (max rok)."), ephemeral=True
            )
            return
        count = await self.bot.db.fetchval("SELECT COUNT(*) FROM reminders WHERE user_id=?", (interaction.user.id,), 0)
        if count >= MAX_PER_USER:
            await interaction.response.send_message(embed=err("Masz już za dużo przypomnień."), ephemeral=True)
            return
        channel_id = interaction.channel_id
        if prywatnie:
            dm = await interaction.user.create_dm()
            channel_id = dm.id
        await self.bot.db.execute(
            "INSERT INTO reminders(user_id, guild_id, channel_id, text, due_at) VALUES (?, ?, ?, ?, ?)",
            (interaction.user.id, interaction.guild_id, channel_id, tresc[:500], now_ts() + seconds),
        )
        await interaction.response.send_message(
            embed=ok(f"Przypomnę za {format_duration(seconds)} (<t:{int(now_ts() + seconds)}:f>)."), ephemeral=True
        )

    @app_commands.command(name="przypomnienia", description="Twoje aktywne przypomnienia")
    async def list_reminders(self, interaction: discord.Interaction) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT id, text, due_at FROM reminders WHERE user_id=? ORDER BY due_at", (interaction.user.id,)
        )
        text = "\n".join(f"`#{r['id']}` <t:{int(r['due_at'])}:R> — {r['text']}" for r in rows) or "Brak przypomnień."
        await interaction.response.send_message(embed=embed("⏰ Przypomnienia", text), ephemeral=True)

    @app_commands.command(name="przypomnienie-usun", description="Usuń przypomnienie")
    async def delete_reminder(self, interaction: discord.Interaction, numer: int) -> None:
        await self.bot.db.execute("DELETE FROM reminders WHERE id=? AND user_id=?", (numer, interaction.user.id))
        await interaction.response.send_message(embed=ok("Usunięto (jeśli istniało)."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Reminders(bot))
