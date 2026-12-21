"""Moderation: ban/kick/timeout/warn with automatic escalation, purge, slowmode, lock."""

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import COLOR_ERR, COLOR_WARN, GameBot, embed, err, is_mod, ok
from gamebot.utils import format_duration, now_ts, parse_duration

MAX_TIMEOUT = 28 * 86400


class Moderation(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    # Shared API (used by automod) ------------------------------------------------

    async def record_case(
        self, guild: discord.Guild, user: discord.abc.User, moderator: discord.abc.User, action: str, reason: str
    ) -> int:
        case_id = await self.bot.db.execute(
            "INSERT INTO mod_cases(guild_id, user_id, moderator_id, action, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (guild.id, user.id, moderator.id, action, reason, now_ts()),
        )
        e = embed(f"Sprawa #{case_id}: {action}", color=COLOR_WARN)
        e.add_field(name="Użytkownik", value=f"{user.mention} (`{user.id}`)")
        e.add_field(name="Moderator", value=moderator.mention)
        e.add_field(name="Powód", value=reason or "—", inline=False)
        await self.bot.send_log(guild, "moderation", e)
        return case_id

    async def notify(self, member: discord.abc.User, guild: discord.Guild, text: str) -> None:
        if not (await self.bot.config(guild)).moderation.dm_on_punish:
            return
        try:
            await member.send(embed=embed(f"Serwer {guild.name}", text, COLOR_WARN))
        except discord.HTTPException:
            pass

    async def add_warning(
        self, member: discord.Member, moderator: discord.abc.User, reason: str
    ) -> tuple[int, str | None]:
        """Add a warning and apply escalation. Returns (active warnings, punishment applied)."""
        guild = member.guild
        await self.bot.db.execute(
            "INSERT INTO warnings(guild_id, user_id, moderator_id, reason, created_at) VALUES (?,?,?,?,?)",
            (guild.id, member.id, moderator.id, reason, now_ts()),
        )
        await self.record_case(guild, member, moderator, "ostrzeżenie", reason)
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM warnings WHERE guild_id=? AND user_id=? AND active=1",
            (guild.id, member.id),
            0,
        )
        await self.notify(member, guild, f"Otrzymujesz ostrzeżenie ({count}). Powód: {reason}")

        cfg = (await self.bot.config(guild)).moderation
        punishment = None
        auto = f"automatycznie po {count} ostrzeżeniach"
        try:
            if cfg.warn_ban_at and count >= cfg.warn_ban_at:
                await guild.ban(member, reason=auto, delete_message_seconds=0)
                punishment = "ban"
            elif cfg.warn_kick_at and count >= cfg.warn_kick_at:
                await guild.kick(member, reason=auto)
                punishment = "wyrzucenie"
            elif cfg.warn_timeout_at and count >= cfg.warn_timeout_at:
                await member.timeout(timedelta(minutes=cfg.warn_timeout_minutes), reason=auto)
                punishment = f"wyciszenie na {format_duration(cfg.warn_timeout_minutes * 60)}"
        except discord.HTTPException:
            punishment = None
        if punishment and guild.me:
            await self.record_case(guild, member, guild.me, punishment, auto)
        return count, punishment

    # Helpers -----------------------------------------------------------------------

    @staticmethod
    def _can_act(interaction: discord.Interaction, target: discord.Member) -> str | None:
        actor = interaction.user
        guild = interaction.guild
        assert isinstance(actor, discord.Member) and guild is not None
        if target.id == actor.id:
            return "Nie możesz tego zrobić samemu sobie."
        if target.id == guild.owner_id:
            return "Nie można ukarać właściciela serwera."
        if actor.id != guild.owner_id and target.top_role >= actor.top_role:
            return "Ta osoba ma rolę równą lub wyższą od Twojej."
        if guild.me and target.top_role >= guild.me.top_role:
            return "Rola bota jest za nisko, przesuń ją wyżej w ustawieniach serwera."
        return None

    # Commands ------------------------------------------------------------------------

    @app_commands.command(name="ban", description="Zbanuj użytkownika")
    @app_commands.describe(
        uzytkownik="Kogo zbanować", powod="Powód", usun_wiadomosci_dni="Usuń wiadomości z ostatnich dni (0-7)"
    )
    @app_commands.guild_only()
    @is_mod()
    async def ban(
        self,
        interaction: discord.Interaction,
        uzytkownik: discord.Member,
        powod: str = "",
        usun_wiadomosci_dni: app_commands.Range[int, 0, 7] = 0,
    ) -> None:
        if problem := self._can_act(interaction, uzytkownik):
            await interaction.response.send_message(embed=err(problem), ephemeral=True)
            return
        await self.notify(uzytkownik, interaction.guild, f"Zostałeś zbanowany. Powód: {powod or '—'}")
        await interaction.guild.ban(
            uzytkownik, reason=powod or None, delete_message_seconds=usun_wiadomosci_dni * 86400
        )
        case = await self.record_case(interaction.guild, uzytkownik, interaction.user, "ban", powod)
        await interaction.response.send_message(embed=ok(f"{uzytkownik} zbanowany. Sprawa #{case}."))

    @app_commands.command(name="unban", description="Odbanuj użytkownika po ID")
    @app_commands.guild_only()
    @is_mod()
    async def unban(self, interaction: discord.Interaction, user_id: str, powod: str = "") -> None:
        try:
            user = await self.bot.fetch_user(int(user_id))
            await interaction.guild.unban(user, reason=powod or None)
        except (ValueError, discord.NotFound):
            await interaction.response.send_message(embed=err("Nie znaleziono takiego bana."), ephemeral=True)
            return
        await self.record_case(interaction.guild, user, interaction.user, "unban", powod)
        await interaction.response.send_message(embed=ok(f"{user} odbanowany."))

    @app_commands.command(name="kick", description="Wyrzuć użytkownika z serwera")
    @app_commands.guild_only()
    @is_mod()
    async def kick(self, interaction: discord.Interaction, uzytkownik: discord.Member, powod: str = "") -> None:
        if problem := self._can_act(interaction, uzytkownik):
            await interaction.response.send_message(embed=err(problem), ephemeral=True)
            return
        await self.notify(uzytkownik, interaction.guild, f"Zostałeś wyrzucony. Powód: {powod or '—'}")
        await interaction.guild.kick(uzytkownik, reason=powod or None)
        case = await self.record_case(interaction.guild, uzytkownik, interaction.user, "wyrzucenie", powod)
        await interaction.response.send_message(embed=ok(f"{uzytkownik} wyrzucony. Sprawa #{case}."))

    @app_commands.command(name="wycisz", description="Wycisz (timeout) użytkownika")
    @app_commands.describe(czas="Np. 10m, 1h, 2d (max 28 dni)")
    @app_commands.guild_only()
    @is_mod()
    async def mute(
        self, interaction: discord.Interaction, uzytkownik: discord.Member, czas: str = "1h", powod: str = ""
    ) -> None:
        seconds = parse_duration(czas)
        if not seconds or seconds > MAX_TIMEOUT:
            await interaction.response.send_message(
                embed=err("Podaj czas, np. `10m`, `2h`, `3d` (max 28 dni)."), ephemeral=True
            )
            return
        if problem := self._can_act(interaction, uzytkownik):
            await interaction.response.send_message(embed=err(problem), ephemeral=True)
            return
        await uzytkownik.timeout(timedelta(seconds=seconds), reason=powod or None)
        await self.notify(
            uzytkownik, interaction.guild, f"Wyciszono Cię na {format_duration(seconds)}. Powód: {powod or '—'}"
        )
        case = await self.record_case(
            interaction.guild, uzytkownik, interaction.user, f"wyciszenie ({format_duration(seconds)})", powod
        )
        await interaction.response.send_message(
            embed=ok(f"{uzytkownik.mention} wyciszony na {format_duration(seconds)}. Sprawa #{case}.")
        )

    @app_commands.command(name="odcisz", description="Zdejmij wyciszenie")
    @app_commands.guild_only()
    @is_mod()
    async def unmute(self, interaction: discord.Interaction, uzytkownik: discord.Member) -> None:
        await uzytkownik.timeout(None)
        await self.record_case(interaction.guild, uzytkownik, interaction.user, "odciszenie", "")
        await interaction.response.send_message(embed=ok(f"{uzytkownik.mention} odciszony."))

    @app_commands.command(name="ostrzez", description="Daj ostrzeżenie (po kilku ostrzeżeniach kara jest automatyczna)")
    @app_commands.guild_only()
    @is_mod()
    async def warn(self, interaction: discord.Interaction, uzytkownik: discord.Member, powod: str) -> None:
        if problem := self._can_act(interaction, uzytkownik):
            await interaction.response.send_message(embed=err(problem), ephemeral=True)
            return
        await interaction.response.defer()
        count, punishment = await self.add_warning(uzytkownik, interaction.user, powod)
        text = f"{uzytkownik.mention} otrzymuje ostrzeżenie (**{count}**). Powód: {powod}"
        if punishment:
            text += f"\nAutomatyczna kara: **{punishment}**."
        await interaction.followup.send(embed=embed(description=f"⚠️ {text}", color=COLOR_WARN))

    @app_commands.command(name="ostrzezenia", description="Lista ostrzeżeń użytkownika")
    @app_commands.guild_only()
    @is_mod()
    async def warnings(self, interaction: discord.Interaction, uzytkownik: discord.Member) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT id, reason, moderator_id, created_at FROM warnings "
            "WHERE guild_id=? AND user_id=? AND active=1 ORDER BY id DESC LIMIT 25",
            (interaction.guild_id, uzytkownik.id),
        )
        if not rows:
            await interaction.response.send_message(
                embed=ok(f"{uzytkownik} nie ma aktywnych ostrzeżeń."), ephemeral=True
            )
            return
        lines = [f"`#{r['id']}` <t:{int(r['created_at'])}:d> <@{r['moderator_id']}>: {r['reason']}" for r in rows]
        await interaction.response.send_message(
            embed=embed(f"Ostrzeżenia: {uzytkownik} ({len(rows)})", "\n".join(lines), COLOR_WARN), ephemeral=True
        )

    @app_commands.command(name="usun-ostrzezenie", description="Usuń ostrzeżenie po numerze albo wszystkie")
    @app_commands.describe(numer="Numer ostrzeżenia z /ostrzezenia; pomiń, by usunąć wszystkie")
    @app_commands.guild_only()
    @is_mod()
    async def clear_warning(
        self, interaction: discord.Interaction, uzytkownik: discord.Member, numer: int | None = None
    ) -> None:
        if numer is None:
            await self.bot.db.execute(
                "UPDATE warnings SET active=0 WHERE guild_id=? AND user_id=?", (interaction.guild_id, uzytkownik.id)
            )
            text = f"Usunięto wszystkie ostrzeżenia {uzytkownik.mention}."
        else:
            await self.bot.db.execute(
                "UPDATE warnings SET active=0 WHERE id=? AND guild_id=? AND user_id=?",
                (numer, interaction.guild_id, uzytkownik.id),
            )
            text = f"Usunięto ostrzeżenie #{numer}."
        await interaction.response.send_message(embed=ok(text), ephemeral=True)

    @app_commands.command(name="sprawy", description="Historia kar użytkownika")
    @app_commands.guild_only()
    @is_mod()
    async def cases(self, interaction: discord.Interaction, uzytkownik: discord.User) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT id, action, reason, created_at FROM mod_cases WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 20",
            (interaction.guild_id, uzytkownik.id),
        )
        text = (
            "\n".join(f"`#{r['id']}` <t:{int(r['created_at'])}:d> **{r['action']}** {r['reason']}" for r in rows)
            or "Brak spraw."
        )
        await interaction.response.send_message(embed=embed(f"Sprawy: {uzytkownik}", text), ephemeral=True)

    @app_commands.command(name="wyczysc", description="Usuń ostatnie wiadomości z kanału")
    @app_commands.describe(ilosc="Ile wiadomości (1-200)", uzytkownik="Tylko wiadomości tej osoby")
    @app_commands.guild_only()
    @is_mod()
    async def purge(
        self,
        interaction: discord.Interaction,
        ilosc: app_commands.Range[int, 1, 200],
        uzytkownik: discord.Member | None = None,
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel | discord.Thread | discord.VoiceChannel):
            await interaction.response.send_message(embed=err("Tu nie da się czyścić wiadomości."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        check = (lambda m: m.author.id == uzytkownik.id) if uzytkownik else (lambda m: True)
        deleted = await channel.purge(limit=ilosc, check=check, reason=f"/wyczysc przez {interaction.user}")
        await interaction.followup.send(embed=ok(f"Usunięto {len(deleted)} wiadomości."), ephemeral=True)

    @app_commands.command(name="slowmode", description="Ustaw tryb powolny na kanale")
    @app_commands.describe(czas="Np. 5s, 1m; 0 wyłącza")
    @app_commands.guild_only()
    @is_mod()
    async def slowmode(self, interaction: discord.Interaction, czas: str) -> None:
        seconds = 0 if czas.strip() == "0" else parse_duration(czas)
        if seconds is None or seconds > 21600 or not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message(embed=err("Podaj czas od 0 do 6h."), ephemeral=True)
            return
        await interaction.channel.edit(slowmode_delay=seconds)
        text = "Tryb powolny wyłączony." if seconds == 0 else f"Tryb powolny: {format_duration(seconds)}."
        await interaction.response.send_message(embed=ok(text))

    async def _set_lock(self, interaction: discord.Interaction, locked: bool) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(embed=err("Działa tylko na kanałach tekstowych."), ephemeral=True)
            return
        overwrite = channel.overwrites_for(interaction.guild.default_role)
        overwrite.send_messages = False if locked else None
        await channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
        text = "🔒 Kanał zablokowany." if locked else "🔓 Kanał odblokowany."
        await interaction.response.send_message(embed=embed(description=text, color=COLOR_ERR if locked else None))

    @app_commands.command(name="zablokuj", description="Zablokuj pisanie na kanale")
    @app_commands.guild_only()
    @is_mod()
    async def lock(self, interaction: discord.Interaction) -> None:
        await self._set_lock(interaction, True)

    @app_commands.command(name="odblokuj", description="Odblokuj pisanie na kanale")
    @app_commands.guild_only()
    @is_mod()
    async def unlock(self, interaction: discord.Interaction) -> None:
        await self._set_lock(interaction, False)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Moderation(bot))
