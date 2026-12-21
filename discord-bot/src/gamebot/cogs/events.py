"""Community events (game nights, tournaments) with sign-up buttons and reminders."""

from datetime import UTC, datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import COLOR_ERR, GameBot, embed, err, member_is_mod, ok
from gamebot.utils import now_ts, parse_when

STATUSES = {
    "yes": ("✅", "Biorę udział", discord.ButtonStyle.success),
    "maybe": ("🤔", "Może", discord.ButtonStyle.secondary),
    "no": ("❌", "Nie mogę", discord.ButtonStyle.danger),
}


async def event_embed(bot: GameBot, event_id: int) -> discord.Embed:
    row = await bot.db.fetchone("SELECT * FROM events WHERE id=?", (event_id,))
    signups = await bot.db.fetchall(
        "SELECT user_id, status FROM event_signups WHERE event_id=? ORDER BY signed_at", (event_id,)
    )
    by_status: dict[str, list[int]] = {k: [] for k in STATUSES}
    for s in signups:
        by_status[s["status"]].append(s["user_id"])
    title = f"📅 {row['title']}" + (" (odwołane)" if row["cancelled"] else "")
    desc = [row["description"]] if row["description"] else []
    desc.append(f"**Start:** <t:{int(row['starts_at'])}:F> (<t:{int(row['starts_at'])}:R>)")
    if row["game"]:
        desc.append(f"**Gra:** {row['game']}")
    desc.append(f"**Organizator:** <@{row['creator_id']}>")
    e = embed(title, "\n".join(desc), COLOR_ERR if row["cancelled"] else None)
    yes = by_status["yes"]
    limit = row["max_slots"]
    main, reserve = (yes[:limit], yes[limit:]) if limit else (yes, [])
    header = f"✅ Biorą udział ({len(main)}{f'/{limit}' if limit else ''})"
    e.add_field(name=header, value="\n".join(f"<@{u}>" for u in main) or "—")
    if reserve:
        e.add_field(name=f"🪑 Rezerwa ({len(reserve)})", value="\n".join(f"<@{u}>" for u in reserve))
    e.add_field(
        name=f"🤔 Może ({len(by_status['maybe'])})", value="\n".join(f"<@{u}>" for u in by_status["maybe"]) or "—"
    )
    e.add_field(name=f"❌ Nie ({len(by_status['no'])})", value="\n".join(f"<@{u}>" for u in by_status["no"]) or "—")
    e.set_footer(text=f"Event #{event_id}")
    return e


class SignupButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:ev:(?P<id>\d+):(?P<s>yes|maybe|no)"):
    def __init__(self, event_id: int, status: str, disabled: bool = False) -> None:
        emoji, label, style = STATUSES[status]
        super().__init__(
            discord.ui.Button(
                emoji=emoji, label=label, style=style, custom_id=f"gb:ev:{event_id}:{status}", disabled=disabled
            )
        )
        self.event_id = event_id
        self.status = status

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls(int(match["id"]), match["s"])

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: GameBot = interaction.client  # type: ignore[assignment]
        row = await bot.db.fetchone("SELECT cancelled, starts_at FROM events WHERE id=?", (self.event_id,))
        if row is None or row["cancelled"] or row["starts_at"] < now_ts():
            await interaction.response.send_message(embed=err("Zapisy na ten event są zamknięte."), ephemeral=True)
            return
        await bot.db.execute(
            "INSERT INTO event_signups(event_id, user_id, status, signed_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(event_id, user_id) DO UPDATE SET status=excluded.status, "
            "signed_at=CASE WHEN event_signups.status = excluded.status THEN event_signups.signed_at ELSE excluded.signed_at END",
            (self.event_id, interaction.user.id, self.status, now_ts()),
        )
        await interaction.response.edit_message(embed=await event_embed(bot, self.event_id))


def event_view(event_id: int, disabled: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for status in STATUSES:
        view.add_item(SignupButton(event_id, status, disabled))
    return view


class Events(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(SignupButton)
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    @tasks.loop(minutes=1)
    async def loop(self) -> None:
        now = now_ts()
        rows = await self.bot.db.fetchall(
            "SELECT * FROM events WHERE reminded=0 AND cancelled=0 AND starts_at > ?", (now - 3600,)
        )
        for row in rows:
            cfg = (await self.bot.config(row["guild_id"])).events
            if row["starts_at"] - cfg.remind_minutes_before * 60 > now:
                continue
            await self.bot.db.execute("UPDATE events SET reminded=1 WHERE id=?", (row["id"],))
            users = await self.bot.db.fetchall(
                "SELECT user_id FROM event_signups WHERE event_id=? AND status IN ('yes', 'maybe')", (row["id"],)
            )
            channel = self.bot.get_channel(row["channel_id"])
            if isinstance(channel, discord.TextChannel) and users:
                mentions = " ".join(f"<@{u['user_id']}>" for u in users)
                try:
                    await channel.send(f"⏰ **{row['title']}** startuje <t:{int(row['starts_at'])}:R>! {mentions}")
                except discord.HTTPException:
                    pass

    @loop.before_loop
    async def before_loop(self) -> None:
        await self.bot.wait_until_ready()

    group = app_commands.Group(name="event", description="Wydarzenia i zapisy", guild_only=True)

    @group.command(name="utworz", description="Utwórz event z zapisami")
    @app_commands.describe(
        tytul="Nazwa, np. Turniej Mario Kart",
        kiedy="Np. 2026-12-24 20:00, 24.12 20:00, jutro 19:30, za 2h",
        gra="Jaka gra",
        limit="Maksymalna liczba miejsc (reszta trafia na rezerwę)",
        opis="Szczegóły",
        kanal="Gdzie opublikować",
    )
    async def create(
        self,
        interaction: discord.Interaction,
        tytul: str,
        kiedy: str,
        gra: str = "",
        limit: app_commands.Range[int, 1, 500] | None = None,
        opis: str = "",
        kanal: discord.TextChannel | None = None,
    ) -> None:
        when = parse_when(kiedy, datetime.now(UTC))
        if when is None or when.timestamp() <= now_ts():
            await interaction.response.send_message(
                embed=err("Nie rozumiem daty albo jest w przeszłości. Np. `24.12 20:00`, `jutro 19:30`."),
                ephemeral=True,
            )
            return
        cfg = (await self.bot.config(interaction.guild_id)).events
        channel = (
            kanal or (interaction.guild.get_channel(cfg.channel_id) if cfg.channel_id else None) or interaction.channel
        )
        event_id = await self.bot.db.execute(
            "INSERT INTO events(guild_id, channel_id, creator_id, title, description, game, starts_at, max_slots) VALUES (?,?,?,?,?,?,?,?)",
            (interaction.guild_id, channel.id, interaction.user.id, tytul, opis, gra, when.timestamp(), limit),
        )
        message = await channel.send(embed=await event_embed(self.bot, event_id), view=event_view(event_id))  # type: ignore[union-attr]
        await self.bot.db.execute("UPDATE events SET message_id=? WHERE id=?", (message.id, event_id))
        await interaction.response.send_message(
            embed=ok(f"Event #{event_id} opublikowany: {message.jump_url}"), ephemeral=True
        )

    @group.command(name="lista", description="Nadchodzące eventy")
    async def list_events(self, interaction: discord.Interaction) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT id, title, starts_at, channel_id, message_id FROM events WHERE guild_id=? AND cancelled=0 AND starts_at > ? ORDER BY starts_at LIMIT 15",
            (interaction.guild_id, now_ts()),
        )
        lines = [
            f"`#{r['id']}` <t:{int(r['starts_at'])}:f> — [{r['title']}](https://discord.com/channels/{interaction.guild_id}/{r['channel_id']}/{r['message_id']})"
            for r in rows
        ]
        await interaction.response.send_message(
            embed=embed("📅 Nadchodzące eventy", "\n".join(lines) or "Brak zaplanowanych eventów.")
        )

    @group.command(name="anuluj", description="Odwołaj event")
    async def cancel(self, interaction: discord.Interaction, numer: int) -> None:
        row = await self.bot.db.fetchone(
            "SELECT * FROM events WHERE id=? AND guild_id=?", (numer, interaction.guild_id)
        )
        if row is None:
            await interaction.response.send_message(embed=err("Nie ma takiego eventu."), ephemeral=True)
            return
        if row["creator_id"] != interaction.user.id and not await member_is_mod(self.bot, interaction.user):  # type: ignore[arg-type]
            await interaction.response.send_message(
                embed=err("Odwołać może organizator albo moderacja."), ephemeral=True
            )
            return
        await self.bot.db.execute("UPDATE events SET cancelled=1 WHERE id=?", (numer,))
        channel = self.bot.get_channel(row["channel_id"])
        if isinstance(channel, discord.TextChannel) and row["message_id"]:
            try:
                message = await channel.fetch_message(row["message_id"])
                await message.edit(embed=await event_embed(self.bot, numer), view=event_view(numer, True))
            except discord.HTTPException:
                pass
        await interaction.response.send_message(embed=ok(f"Event #{numer} odwołany."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Events(bot))
