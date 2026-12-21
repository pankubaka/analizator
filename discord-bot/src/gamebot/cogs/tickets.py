"""Support tickets: panel button -> private channel -> close with transcript."""

import asyncio
import io

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import COLOR_ERR, GameBot, embed, err, is_admin, member_is_mod, ok
from gamebot.utils import now_ts, render_template


async def _ticket_row(bot: GameBot, channel_id: int):
    return await bot.db.fetchone("SELECT * FROM tickets WHERE channel_id=? AND status='open'", (channel_id,))


async def close_ticket(interaction: discord.Interaction, reason: str = "") -> None:
    bot: GameBot = interaction.client  # type: ignore[assignment]
    channel = interaction.channel
    row = await _ticket_row(bot, channel.id) if channel else None
    if row is None or not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(embed=err("To nie jest otwarty ticket."), ephemeral=True)
        return
    member = interaction.user
    assert isinstance(member, discord.Member)
    if member.id != row["user_id"] and not await _is_staff(bot, member):
        await interaction.response.send_message(embed=err("Ticket może zamknąć autor albo ekipa."), ephemeral=True)
        return
    await interaction.response.send_message(embed=embed(description="🔒 Zamykam ticket za 5 sekund…", color=COLOR_ERR))

    lines = [f"Ticket #{row['id']} | {channel.name} | temat: {row['topic']}", ""]
    async for msg in channel.history(limit=1000, oldest_first=True):
        stamp = msg.created_at.strftime("%Y-%m-%d %H:%M")
        content = msg.content or ""
        if msg.embeds:
            content += " " + " ".join((e.description or e.title or "") for e in msg.embeds)
        if msg.attachments:
            content += " " + " ".join(a.url for a in msg.attachments)
        lines.append(f"[{stamp}] {msg.author}: {content.strip()}")
    transcript = "\n".join(lines).encode()

    await bot.db.execute("UPDATE tickets SET status='closed', closed_at=? WHERE id=?", (now_ts(), row["id"]))
    cfg = (await bot.config(channel.guild)).tickets
    summary = embed(
        f"Ticket #{row['id']} zamknięty",
        f"Autor: <@{row['user_id']}>\nZamknął: {member.mention}\nPowód: {reason or '—'}",
    )
    if cfg.transcript_channel_id and (log := channel.guild.get_channel(cfg.transcript_channel_id)):
        try:
            await log.send(embed=summary, file=discord.File(io.BytesIO(transcript), f"ticket-{row['id']}.txt"))
        except discord.HTTPException:
            pass
    author = channel.guild.get_member(row["user_id"])
    if author:
        try:
            await author.send(embed=summary, file=discord.File(io.BytesIO(transcript), f"ticket-{row['id']}.txt"))
        except discord.HTTPException:
            pass
    await asyncio.sleep(5)
    try:
        await channel.delete(reason=f"Ticket zamknięty przez {member}")
    except discord.HTTPException:
        pass


async def _is_staff(bot: GameBot, member: discord.Member) -> bool:
    cfg = (await bot.config(member.guild)).tickets
    return await member_is_mod(bot, member) or any(r.id in cfg.staff_role_ids for r in member.roles)


class TicketModal(discord.ui.Modal, title="Nowe zgłoszenie"):
    topic = discord.ui.TextInput(label="W czym możemy pomóc?", style=discord.TextStyle.paragraph, max_length=500)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot: GameBot = interaction.client  # type: ignore[assignment]
        guild = interaction.guild
        member = interaction.user
        assert guild is not None and isinstance(member, discord.Member)
        cfg = (await bot.config(guild)).tickets
        open_count = await bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets WHERE guild_id=? AND user_id=? AND status='open'", (guild.id, member.id), 0
        )
        if open_count >= cfg.max_open_per_user:
            await interaction.response.send_message(embed=err("Masz już otwarty ticket."), ephemeral=True)
            return

        overwrites: dict = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, attach_files=True, read_message_history=True
            ),
        }
        if guild.me:
            overwrites[guild.me] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True
            )
        staff_roles = [r for rid in cfg.staff_role_ids if (r := guild.get_role(rid))]
        admin_name = (await bot.config(guild)).general.admin_role.lower()
        staff_roles += [r for r in guild.roles if r.name.lower() == admin_name and r not in staff_roles]
        for role in staff_roles:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

        category = guild.get_channel(cfg.category_id) if cfg.category_id else None
        ticket_id = await bot.db.execute(
            "INSERT INTO tickets(guild_id, channel_id, user_id, topic, created_at) VALUES (?, 0, ?, ?, ?)",
            (guild.id, member.id, self.topic.value, now_ts()),
        )
        try:
            channel = await guild.create_text_channel(
                f"ticket-{ticket_id}-{member.name}"[:90],
                category=category if isinstance(category, discord.CategoryChannel) else None,
                overwrites=overwrites,
                topic=f"Ticket #{ticket_id} od {member}: {self.topic.value[:200]}",
            )
        except discord.HTTPException:
            await bot.db.execute("DELETE FROM tickets WHERE id=?", (ticket_id,))
            await interaction.response.send_message(
                embed=err("Nie mogę utworzyć kanału (brak uprawnień)."), ephemeral=True
            )
            return
        await bot.db.execute("UPDATE tickets SET channel_id=? WHERE id=?", (channel.id, ticket_id))

        view = discord.ui.View(timeout=None)
        view.add_item(CloseTicketButton())
        e = embed(f"Ticket #{ticket_id}", render_template(cfg.open_message, user=member.mention))
        e.add_field(name="Temat", value=self.topic.value, inline=False)
        mentions = " ".join(r.mention for r in staff_roles)
        await channel.send(content=f"{member.mention} {mentions}", embed=e, view=view)
        await interaction.response.send_message(embed=ok(f"Ticket utworzony: {channel.mention}"), ephemeral=True)


class OpenTicketButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:ticket:open"):
    def __init__(self) -> None:
        super().__init__(
            discord.ui.Button(
                label="Otwórz ticket", emoji="🎫", style=discord.ButtonStyle.primary, custom_id="gb:ticket:open"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls()

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TicketModal())


class CloseTicketButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:ticket:close"):
    def __init__(self) -> None:
        super().__init__(
            discord.ui.Button(
                label="Zamknij", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="gb:ticket:close"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls()

    async def callback(self, interaction: discord.Interaction) -> None:
        await close_ticket(interaction)


class Tickets(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(OpenTicketButton, CloseTicketButton)

    @app_commands.command(name="ticket-panel", description="Wyślij panel do zakładania ticketów")
    @app_commands.describe(
        kategoria="Kategoria, w której będą tworzone tickety",
        ekipa="Rola ekipy widzącej tickety",
        logi="Kanał na zapisy rozmów",
    )
    @app_commands.guild_only()
    @is_admin()
    async def ticket_panel(
        self,
        interaction: discord.Interaction,
        kategoria: discord.CategoryChannel | None = None,
        ekipa: discord.Role | None = None,
        logi: discord.TextChannel | None = None,
        tytul: str = "🎫 Potrzebujesz pomocy?",
        opis: str = "Kliknij przycisk, aby napisać prywatnie do administracji.",
    ) -> None:
        config = await self.bot.config(interaction.guild_id)
        if kategoria:
            config.tickets.category_id = kategoria.id
        if ekipa and ekipa.id not in config.tickets.staff_role_ids:
            config.tickets.staff_role_ids.append(ekipa.id)
        if logi:
            config.tickets.transcript_channel_id = logi.id
        await self.bot.db.save_config(interaction.guild_id, config)
        view = discord.ui.View(timeout=None)
        view.add_item(OpenTicketButton())
        await interaction.channel.send(embed=embed(tytul, opis), view=view)  # type: ignore[union-attr]
        await interaction.response.send_message(embed=ok("Panel ticketów wysłany."), ephemeral=True)

    ticket = app_commands.Group(name="ticket", description="Zarządzanie ticketem", guild_only=True)

    @ticket.command(name="zamknij", description="Zamknij bieżący ticket")
    async def close(self, interaction: discord.Interaction, powod: str = "") -> None:
        await close_ticket(interaction, powod)

    @ticket.command(name="dodaj", description="Dodaj osobę do ticketu")
    async def add(self, interaction: discord.Interaction, uzytkownik: discord.Member) -> None:
        if not await _ticket_row(self.bot, interaction.channel_id) or not await _is_staff(self.bot, interaction.user):
            await interaction.response.send_message(embed=err("Tylko ekipa, w kanale ticketu."), ephemeral=True)
            return
        await interaction.channel.set_permissions(
            uzytkownik, view_channel=True, send_messages=True, read_message_history=True
        )  # type: ignore[union-attr]
        await interaction.response.send_message(embed=ok(f"Dodano {uzytkownik.mention} do ticketu."))

    @ticket.command(name="usun", description="Usuń osobę z ticketu")
    async def remove(self, interaction: discord.Interaction, uzytkownik: discord.Member) -> None:
        if not await _ticket_row(self.bot, interaction.channel_id) or not await _is_staff(self.bot, interaction.user):
            await interaction.response.send_message(embed=err("Tylko ekipa, w kanale ticketu."), ephemeral=True)
            return
        await interaction.channel.set_permissions(uzytkownik, overwrite=None)  # type: ignore[union-attr]
        await interaction.response.send_message(embed=ok(f"Usunięto {uzytkownik.mention} z ticketu."))


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Tickets(bot))
