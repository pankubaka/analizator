"""Giveaways with a join button, timed draw and reroll."""

import random

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import COLOR_OK, GameBot, embed, err, is_admin, ok
from gamebot.utils import now_ts, parse_duration


def giveaway_embed(row, entries: int, winners: list[int] | None = None) -> discord.Embed:
    lines = [f"Zwycięzców: **{row['winners']}**", f"Organizator: <@{row['host_id']}>"]
    if row["required_role_id"]:
        lines.append(f"Wymagana rola: <@&{row['required_role_id']}>")
    if winners is None:
        lines.append(f"Koniec: <t:{int(row['ends_at'])}:R>")
        lines.append(f"Uczestników: **{entries}**")
        e = embed(f"🎁 {row['prize']}", "\n".join(lines))
    else:
        lines.append(f"Uczestników: **{entries}**")
        lines.append("Wygrali: " + (", ".join(f"<@{w}>" for w in winners) or "nikt (brak uczestników)"))
        e = embed(f"🎁 {row['prize']} (zakończony)", "\n".join(lines), COLOR_OK)
    e.set_footer(text=f"Giveaway #{row['id']}")
    return e


class JoinGiveawayButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:gw:(?P<id>\d+)"):
    def __init__(self, giveaway_id: int, disabled: bool = False) -> None:
        super().__init__(
            discord.ui.Button(
                label="Biorę udział",
                emoji="🎉",
                style=discord.ButtonStyle.success,
                custom_id=f"gb:gw:{giveaway_id}",
                disabled=disabled,
            )
        )
        self.giveaway_id = giveaway_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: GameBot = interaction.client  # type: ignore[assignment]
        row = await bot.db.fetchone("SELECT * FROM giveaways WHERE id=?", (self.giveaway_id,))
        if row is None or row["ended"]:
            await interaction.response.send_message(embed=err("Ten giveaway już się zakończył."), ephemeral=True)
            return
        member = interaction.user
        if (
            row["required_role_id"]
            and isinstance(member, discord.Member)
            and not member.get_role(row["required_role_id"])
        ):
            await interaction.response.send_message(
                embed=err(f"Potrzebujesz roli <@&{row['required_role_id']}>."), ephemeral=True
            )
            return
        exists = await bot.db.fetchone(
            "SELECT 1 FROM giveaway_entries WHERE giveaway_id=? AND user_id=?", (self.giveaway_id, member.id)
        )
        if exists:
            await bot.db.execute(
                "DELETE FROM giveaway_entries WHERE giveaway_id=? AND user_id=?", (self.giveaway_id, member.id)
            )
            text = "Wypisano Cię z giveawaya."
        else:
            await bot.db.execute(
                "INSERT INTO giveaway_entries(giveaway_id, user_id) VALUES (?, ?)", (self.giveaway_id, member.id)
            )
            text = "Jesteś w grze! Powodzenia 🍀 (kliknij ponownie, żeby się wypisać)"
        count = await bot.db.fetchval(
            "SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id=?", (self.giveaway_id,), 0
        )
        await interaction.response.send_message(embed=ok(text), ephemeral=True)
        try:
            await interaction.message.edit(embed=giveaway_embed(row, count))  # type: ignore[union-attr]
        except discord.HTTPException:
            pass


class Giveaways(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(JoinGiveawayButton)
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    async def draw(self, giveaway_id: int, reroll: bool = False) -> list[int] | None:
        db = self.bot.db
        row = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (giveaway_id,))
        if row is None:
            return None
        entries = [
            r["user_id"]
            for r in await db.fetchall("SELECT user_id FROM giveaway_entries WHERE giveaway_id=?", (giveaway_id,))
        ]
        winners = random.sample(entries, min(row["winners"], len(entries)))
        await db.execute("UPDATE giveaways SET ended=1 WHERE id=?", (giveaway_id,))

        channel = self.bot.get_channel(row["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return winners
        if row["message_id"] and not reroll:
            try:
                message = await channel.fetch_message(row["message_id"])
                view = discord.ui.View(timeout=None)
                view.add_item(JoinGiveawayButton(giveaway_id, disabled=True))
                await message.edit(embed=giveaway_embed(row, len(entries), winners), view=view)
            except discord.HTTPException:
                pass
        if winners:
            prefix = "🔁 Ponowne losowanie! " if reroll else "🎉 "
            await channel.send(
                f"{prefix}Gratulacje {', '.join(f'<@{w}>' for w in winners)}! Wygrywacie **{row['prize']}**!"
            )
        else:
            await channel.send(f"Giveaway **{row['prize']}** zakończony bez uczestników. 😢")
        return winners

    @tasks.loop(seconds=20)
    async def loop(self) -> None:
        rows = await self.bot.db.fetchall("SELECT id FROM giveaways WHERE ended=0 AND ends_at <= ?", (now_ts(),))
        for row in rows:
            await self.draw(row["id"])

    @loop.before_loop
    async def before_loop(self) -> None:
        await self.bot.wait_until_ready()

    group = app_commands.Group(name="giveaway", description="Konkursy z nagrodami", guild_only=True)

    @group.command(name="start", description="Rozpocznij giveaway")
    @app_commands.describe(nagroda="Co jest do wygrania", czas="Jak długo, np. 1h, 2d", zwyciezcy="Ilu zwycięzców")
    @is_admin()
    async def start(
        self,
        interaction: discord.Interaction,
        nagroda: str,
        czas: str,
        zwyciezcy: app_commands.Range[int, 1, 50] = 1,
        wymagana_rola: discord.Role | None = None,
        kanal: discord.TextChannel | None = None,
    ) -> None:
        seconds = parse_duration(czas)
        if not seconds:
            await interaction.response.send_message(embed=err("Podaj czas, np. `30m`, `1d`."), ephemeral=True)
            return
        channel = kanal or interaction.channel
        gid = await self.bot.db.execute(
            "INSERT INTO giveaways(guild_id, channel_id, host_id, prize, winners, required_role_id, ends_at) VALUES (?,?,?,?,?,?,?)",
            (
                interaction.guild_id,
                channel.id,
                interaction.user.id,
                nagroda,
                zwyciezcy,
                wymagana_rola.id if wymagana_rola else None,
                now_ts() + seconds,
            ),
        )
        row = await self.bot.db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
        view = discord.ui.View(timeout=None)
        view.add_item(JoinGiveawayButton(gid))
        message = await channel.send(embed=giveaway_embed(row, 0), view=view)  # type: ignore[union-attr]
        await self.bot.db.execute("UPDATE giveaways SET message_id=? WHERE id=?", (message.id, gid))
        await interaction.response.send_message(
            embed=ok(f"Giveaway #{gid} wystartował w {channel.mention}."), ephemeral=True
        )  # type: ignore[union-attr]

    @group.command(name="zakoncz", description="Zakończ giveaway teraz")
    @is_admin()
    async def end(self, interaction: discord.Interaction, numer: int) -> None:
        row = await self.bot.db.fetchone(
            "SELECT ended FROM giveaways WHERE id=? AND guild_id=?", (numer, interaction.guild_id)
        )
        if row is None or row["ended"]:
            await interaction.response.send_message(embed=err("Nie ma takiego aktywnego giveawaya."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self.draw(numer)
        await interaction.followup.send(embed=ok("Zakończono."), ephemeral=True)

    @group.command(name="losuj-ponownie", description="Wylosuj nowych zwycięzców")
    @is_admin()
    async def reroll(self, interaction: discord.Interaction, numer: int) -> None:
        row = await self.bot.db.fetchone(
            "SELECT ended FROM giveaways WHERE id=? AND guild_id=?", (numer, interaction.guild_id)
        )
        if row is None or not row["ended"]:
            await interaction.response.send_message(
                embed=err("Można losować ponownie tylko zakończone giveawaye."), ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        await self.draw(numer, reroll=True)
        await interaction.followup.send(embed=ok("Wylosowano ponownie."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Giveaways(bot))
