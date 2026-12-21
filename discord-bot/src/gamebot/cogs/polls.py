"""Button polls with live results and optional end time."""

import json

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import COLOR_OK, GameBot, embed, err, ok
from gamebot.utils import now_ts, parse_duration, progress_bar

NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


async def poll_embed(bot: GameBot, poll_id: int) -> discord.Embed:
    row = await bot.db.fetchone("SELECT * FROM polls WHERE id=?", (poll_id,))
    options = json.loads(row["options"])
    counts = {
        r["option_index"]: r["n"]
        for r in await bot.db.fetchall(
            "SELECT option_index, COUNT(*) AS n FROM poll_votes WHERE poll_id=? GROUP BY option_index", (poll_id,)
        )
    }
    voters = await bot.db.fetchval("SELECT COUNT(DISTINCT user_id) FROM poll_votes WHERE poll_id=?", (poll_id,), 0)
    total = sum(counts.values()) or 1
    lines = []
    for i, option in enumerate(options):
        n = counts.get(i, 0)
        lines.append(f"{NUMBERS[i]} **{option}**\n{progress_bar(n, total)} {n} ({round(100 * n / total)}%)")
    footer = [f"Głosujących: {voters}"]
    if row["multiple"]:
        footer.append("można wybrać kilka")
    if row["ends_at"] and not row["ended"]:
        lines.append(f"\nKoniec: <t:{int(row['ends_at'])}:R>")
    title = f"📊 {row['question']}" + (" (zakończona)" if row["ended"] else "")
    e = embed(title, "\n".join(lines), COLOR_OK if row["ended"] else None)
    e.set_footer(text=" • ".join(footer) + f" • Ankieta #{poll_id}")
    return e


class VoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:poll:(?P<id>\d+):(?P<i>\d+)"):
    def __init__(self, poll_id: int, index: int, label: str = "", disabled: bool = False) -> None:
        super().__init__(
            discord.ui.Button(
                emoji=NUMBERS[index],
                label=label[:70] or None,
                style=discord.ButtonStyle.secondary,
                custom_id=f"gb:poll:{poll_id}:{index}",
                disabled=disabled,
            )
        )
        self.poll_id = poll_id
        self.index = index

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls(int(match["id"]), int(match["i"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: GameBot = interaction.client  # type: ignore[assignment]
        row = await bot.db.fetchone("SELECT ended, multiple FROM polls WHERE id=?", (self.poll_id,))
        if row is None or row["ended"]:
            await interaction.response.send_message(embed=err("Ankieta jest zamknięta."), ephemeral=True)
            return
        uid = interaction.user.id
        existing = await bot.db.fetchone(
            "SELECT 1 FROM poll_votes WHERE poll_id=? AND user_id=? AND option_index=?", (self.poll_id, uid, self.index)
        )
        if existing:
            await bot.db.execute(
                "DELETE FROM poll_votes WHERE poll_id=? AND user_id=? AND option_index=?",
                (self.poll_id, uid, self.index),
            )
        else:
            if not row["multiple"]:
                await bot.db.execute("DELETE FROM poll_votes WHERE poll_id=? AND user_id=?", (self.poll_id, uid))
            await bot.db.execute(
                "INSERT INTO poll_votes(poll_id, user_id, option_index) VALUES (?, ?, ?)",
                (self.poll_id, uid, self.index),
            )
        await interaction.response.edit_message(embed=await poll_embed(bot, self.poll_id))


def poll_view(poll_id: int, options: list[str], disabled: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for i, option in enumerate(options):
        view.add_item(VoteButton(poll_id, i, option if len(options) <= 5 else "", disabled))
    return view


class Polls(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(VoteButton)
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    async def finish(self, poll_id: int) -> None:
        await self.bot.db.execute("UPDATE polls SET ended=1 WHERE id=?", (poll_id,))
        row = await self.bot.db.fetchone("SELECT * FROM polls WHERE id=?", (poll_id,))
        channel = self.bot.get_channel(row["channel_id"])
        if isinstance(channel, discord.TextChannel) and row["message_id"]:
            try:
                message = await channel.fetch_message(row["message_id"])
                await message.edit(
                    embed=await poll_embed(self.bot, poll_id), view=poll_view(poll_id, json.loads(row["options"]), True)
                )
            except discord.HTTPException:
                pass

    @tasks.loop(seconds=30)
    async def loop(self) -> None:
        for row in await self.bot.db.fetchall(
            "SELECT id FROM polls WHERE ended=0 AND ends_at IS NOT NULL AND ends_at <= ?", (now_ts(),)
        ):
            await self.finish(row["id"])

    @loop.before_loop
    async def before_loop(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="ankieta", description="Utwórz ankietę z przyciskami")
    @app_commands.describe(
        pytanie="Pytanie",
        opcje="Odpowiedzi rozdzielone znakiem | (max 10), np. Zelda | Mario | Metroid",
        czas="Kiedy zamknąć, np. 1d (puste = bez limitu)",
        wielokrotny="Czy można wybrać kilka odpowiedzi",
    )
    @app_commands.guild_only()
    async def poll(
        self, interaction: discord.Interaction, pytanie: str, opcje: str, czas: str = "", wielokrotny: bool = False
    ) -> None:
        options = [o.strip() for o in opcje.split("|") if o.strip()][:10]
        if len(options) < 2:
            await interaction.response.send_message(
                embed=err("Podaj co najmniej 2 opcje rozdzielone `|`."), ephemeral=True
            )
            return
        ends_at = None
        if czas:
            seconds = parse_duration(czas)
            if not seconds:
                await interaction.response.send_message(
                    embed=err("Nieprawidłowy czas, np. `2h`, `1d`."), ephemeral=True
                )
                return
            ends_at = now_ts() + seconds
        poll_id = await self.bot.db.execute(
            "INSERT INTO polls(guild_id, channel_id, author_id, question, options, multiple, ends_at) VALUES (?,?,?,?,?,?,?)",
            (
                interaction.guild_id,
                interaction.channel_id,
                interaction.user.id,
                pytanie,
                json.dumps(options),
                int(wielokrotny),
                ends_at,
            ),
        )
        await interaction.response.send_message(
            embed=await poll_embed(self.bot, poll_id), view=poll_view(poll_id, options)
        )
        message = await interaction.original_response()
        await self.bot.db.execute("UPDATE polls SET message_id=? WHERE id=?", (message.id, poll_id))

    @app_commands.command(name="ankieta-zamknij", description="Zamknij swoją ankietę")
    @app_commands.guild_only()
    async def close_poll(self, interaction: discord.Interaction, numer: int) -> None:
        from gamebot.bot import member_is_mod

        row = await self.bot.db.fetchone(
            "SELECT author_id, ended FROM polls WHERE id=? AND guild_id=?", (numer, interaction.guild_id)
        )
        if row is None or row["ended"]:
            await interaction.response.send_message(embed=err("Nie ma takiej otwartej ankiety."), ephemeral=True)
            return
        if row["author_id"] != interaction.user.id and not await member_is_mod(self.bot, interaction.user):  # type: ignore[arg-type]
            await interaction.response.send_message(embed=err("Możesz zamknąć tylko swoją ankietę."), ephemeral=True)
            return
        await self.finish(numer)
        await interaction.response.send_message(embed=ok("Ankieta zamknięta."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Polls(bot))
