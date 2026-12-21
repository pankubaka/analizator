"""Nintendo play statistics: link account, profiles, badges, rankings, weekly digest."""

import io
import logging
from datetime import UTC, datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from gamebot.bot import GameBot, embed, err, ok
from gamebot.nintendo import (
    NintendoError,
    PendingLogin,
    exchange_session_token,
    parse_redirect,
    start_login,
)
from gamebot.nintendo_service import format_day
from gamebot.utils import format_minutes, now_ts

log = logging.getLogger(__name__)

PERIODS = [
    app_commands.Choice(name="cały czas", value="all"),
    app_commands.Choice(name="ostatnie 7 dni", value="week"),
    app_commands.Choice(name="ostatnie 30 dni", value="month"),
]

LINK_HELP = (
    "**Jak połączyć konto Nintendo (1 minuta):**\n"
    "1. Kliknij **[ten link logowania Nintendo]({url})** i zaloguj się (strona Nintendo, bot nie widzi hasła).\n"
    "2. Na ekranie **„Wybierz tę osobę / Select this account”** NIE klikaj przycisku. Kliknij go **prawym "
    "przyciskiem → Kopiuj adres linku** (na telefonie: przytrzymaj przycisk → Kopiuj link).\n"
    "3. Wróć tutaj, kliknij **Wklej link** i wklej skopiowany adres (zaczyna się od `npf5c38e31cd085304b://auth#`).\n\n"
    "Bot czyta tylko historię gier (tytuły i czas gry), tak jak aplikacja Nintendo Store. "
    "Dane są szyfrowane, a `/nintendo odlacz` usuwa wszystko. Domyślnie Twoje statystyki są widoczne na serwerze, "
    "zmienisz to przez `/nintendo prywatnosc`."
)


class PasteLinkModal(discord.ui.Modal, title="Połącz konto Nintendo"):
    link = discord.ui.TextInput(
        label="Wklej skopiowany link npf…://auth#…", style=discord.TextStyle.paragraph, max_length=4000
    )

    def __init__(self, cog: "Nintendo", pending: PendingLogin):
        super().__init__()
        self.cog = cog
        self.pending = pending

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        service = self.cog.bot.nintendo
        try:
            code = parse_redirect(self.link.value, self.pending)
            session_token = await exchange_session_token(service.http, code, self.pending)
        except NintendoError as exc:
            await interaction.followup.send(embed=err(str(exc)), ephemeral=True)
            return
        await service.link(interaction.user.id, session_token)
        self.cog.pending.pop(interaction.user.id, None)
        try:
            result = await service.sync(interaction.user.id)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            await interaction.followup.send(
                embed=err(f"Konto połączone, ale pobranie gier się nie udało: {exc}"), ephemeral=True
            )
            return
        await interaction.followup.send(
            embed=ok(f"Połączono! Wczytano **{result.games}** gier. Zobacz `/nintendo profil` albo `/nintendo badge`."),
            ephemeral=True,
        )


class LinkView(discord.ui.View):
    def __init__(self, cog: "Nintendo", pending: PendingLogin):
        super().__init__(timeout=900)
        self.cog = cog
        self.pending = pending

    @discord.ui.button(label="Wklej link", emoji="📋", style=discord.ButtonStyle.primary)
    async def paste(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(PasteLinkModal(self.cog, self.pending))


class Nintendo(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.pending: dict[int, PendingLogin] = {}
        self.last_manual_sync: dict[int, float] = {}
        self.sync_loop.change_interval(seconds=max(1800, bot.settings.nintendo_refresh_interval))
        self.sync_loop.start()
        self.weekly_loop.start()

    async def cog_unload(self) -> None:
        self.sync_loop.cancel()
        self.weekly_loop.cancel()

    @property
    def service(self):
        return self.bot.nintendo

    # Background --------------------------------------------------------------------

    async def announce_new_titles(self, user_id: int, titles: list[str]) -> None:
        account = await self.service.account(user_id)
        if not account or not account["public"] or not titles:
            return
        for guild in self.bot.guilds:
            member = guild.get_member(user_id)
            cfg = (await self.bot.config(guild)).nintendo
            if member is None or not cfg.enabled or not cfg.announce_channel_id:
                continue
            channel = guild.get_channel(cfg.announce_channel_id)
            if isinstance(channel, discord.TextChannel):
                names = ", ".join(f"**{t}**" for t in titles[:5])
                try:
                    await channel.send(embed=embed(description=f"🎮 {member.mention} zaczął(-ęła) grać w {names}!"))
                except discord.HTTPException:
                    pass

    @tasks.loop(hours=6)
    async def sync_loop(self) -> None:
        for user_id in await self.service.linked_user_ids():
            try:
                result = await self.service.sync(user_id)
                await self.announce_new_titles(user_id, result.new_titles)
            except Exception as exc:  # noqa: BLE001
                log.warning("Nintendo sync failed for %s: %s", user_id, exc)

    @sync_loop.before_loop
    async def before_sync(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(hours=1)
    async def weekly_loop(self) -> None:
        now = datetime.now(UTC)
        if now.weekday() != 0 or now.hour != 9:  # Mondays, ~10:00 Polish time
            return
        week_key = now.strftime("%G-W%V")
        for guild in self.bot.guilds:
            cfg = (await self.bot.config(guild)).nintendo
            if not cfg.enabled or not cfg.weekly_summary or not cfg.announce_channel_id:
                continue
            if await self.bot.db.kv_get(f"nin-weekly:{guild.id}") == week_key:
                continue
            await self.bot.db.kv_set(f"nin-weekly:{guild.id}", week_key)
            channel = guild.get_channel(cfg.announce_channel_id)
            if isinstance(channel, discord.TextChannel):
                e = await self.weekly_embed(guild)
                if e:
                    await channel.send(embed=e)

    @weekly_loop.before_loop
    async def before_weekly(self) -> None:
        await self.bot.wait_until_ready()

    async def weekly_embed(self, guild: discord.Guild) -> discord.Embed | None:
        ids = [m.id for m in guild.members]
        players = await self.service.leaderboard(ids, "week", limit=5)
        games = await self.service.popular_games(ids, 7, 5)
        if not players:
            return None
        e = embed("🎮 Tydzień na Nintendo", "Kto w co grał przez ostatnie 7 dni:")
        e.add_field(
            name="Najwięcej grali",
            value="\n".join(
                f"`{i + 1}.` <@{r['user_id']}> — {format_minutes(r['minutes'])}" for i, r in enumerate(players)
            ),
            inline=False,
        )
        if games:
            e.add_field(
                name="Najpopularniejsze gry",
                value="\n".join(
                    f"• **{g['title_name']}** — {g['players']} os., {format_minutes(g['minutes'])}" for g in games
                ),
                inline=False,
            )
        e.set_footer(text="Dołącz do statystyk: /nintendo polacz")
        return e

    # Helpers ------------------------------------------------------------------------

    async def _visible(self, interaction: discord.Interaction, member: discord.abc.User):
        account = await self.service.account(member.id)
        if account is None:
            who = "Nie masz" if member.id == interaction.user.id else f"{member.display_name} nie ma"
            await interaction.response.send_message(
                embed=err(f"{who} połączonego konta Nintendo. `/nintendo polacz`"), ephemeral=True
            )
            return None
        if not account["public"] and member.id != interaction.user.id:
            await interaction.response.send_message(
                embed=err(f"{member.display_name} ukrywa swoje statystyki."), ephemeral=True
            )
            return None
        return account

    # Commands ------------------------------------------------------------------------

    group = app_commands.Group(name="nintendo", description="Statystyki gier z konta Nintendo")

    @group.command(name="polacz", description="Połącz konto Nintendo, by pokazywać swoje statystyki gier")
    async def link(self, interaction: discord.Interaction) -> None:
        url, pending = start_login()
        self.pending[interaction.user.id] = pending
        await interaction.response.send_message(
            embed=embed("🔗 Połącz konto Nintendo", LINK_HELP.format(url=url)),
            view=LinkView(self, pending),
            ephemeral=True,
        )

    @group.command(name="odlacz", description="Odłącz konto Nintendo i usuń wszystkie swoje dane")
    async def unlink(self, interaction: discord.Interaction) -> None:
        await self.service.unlink(interaction.user.id)
        await interaction.response.send_message(embed=ok("Konto odłączone, dane usunięte."), ephemeral=True)

    @group.command(name="prywatnosc", description="Pokazuj albo ukryj swoje statystyki na serwerze")
    async def privacy(self, interaction: discord.Interaction, publiczne: bool) -> None:
        if not await self.service.account(interaction.user.id):
            await interaction.response.send_message(embed=err("Najpierw `/nintendo polacz`."), ephemeral=True)
            return
        await self.service.set_public(interaction.user.id, publiczne)
        text = "Twoje statystyki są widoczne dla innych." if publiczne else "Twoje statystyki widzisz tylko Ty."
        await interaction.response.send_message(embed=ok(text), ephemeral=True)

    @group.command(name="odswiez", description="Pobierz najnowsze dane z Nintendo teraz")
    async def refresh(self, interaction: discord.Interaction) -> None:
        last = self.last_manual_sync.get(interaction.user.id, 0)
        if now_ts() - last < 600:
            await interaction.response.send_message(embed=err("Możesz odświeżać co 10 minut."), ephemeral=True)
            return
        if not await self.service.account(interaction.user.id):
            await interaction.response.send_message(embed=err("Najpierw `/nintendo polacz`."), ephemeral=True)
            return
        self.last_manual_sync[interaction.user.id] = now_ts()
        await interaction.response.defer(ephemeral=True)
        try:
            result = await self.service.sync(interaction.user.id)
        except Exception as exc:  # noqa: BLE001
            await interaction.followup.send(embed=err(f"Nie udało się: {exc}"))
            return
        await self.announce_new_titles(interaction.user.id, result.new_titles)
        await interaction.followup.send(embed=ok(f"Odświeżono: {result.games} gier."))

    @group.command(name="profil", description="Statystyki gier: łączny czas, ulubione i ostatnio grane")
    async def profile(self, interaction: discord.Interaction, uzytkownik: discord.Member | None = None) -> None:
        member = uzytkownik or interaction.user
        account = await self._visible(interaction, member)
        if account is None:
            return
        total, titles = await self.service.totals(member.id)
        week = await self.service.week_minutes(member.id)
        top = await self.service.top_games(member.id, 5)
        recent = await self.service.recent_games(member.id, 5)
        e = embed(f"🎮 {member.display_name} na Nintendo")
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="Łącznie", value=f"{format_minutes(total)} • {titles} gier")
        e.add_field(name="Ostatnie 7 dni", value=format_minutes(week))
        e.add_field(
            name="Najczęściej grane",
            value="\n".join(
                f"`{i + 1}.` **{g['title_name']}** — {format_minutes(g['total_minutes'])}" for i, g in enumerate(top)
            )
            or "—",
            inline=False,
        )
        e.add_field(
            name="Ostatnio grane",
            value="\n".join(f"• **{g['title_name']}** ({format_day(g['last_played'])})" for g in recent) or "—",
            inline=False,
        )
        if account["last_sync"]:
            e.set_footer(text="Dane z konta Nintendo")
            e.timestamp = datetime.fromtimestamp(account["last_sync"], UTC)
        await interaction.response.send_message(embed=e)

    @group.command(name="badge", description="Obrazek z ostatnio granymi (albo najczęściej granymi) tytułami")
    @app_commands.choices(
        tryb=[
            app_commands.Choice(name="ostatnio grane", value="recent"),
            app_commands.Choice(name="najczęściej grane", value="top"),
        ]
    )
    async def badge(
        self,
        interaction: discord.Interaction,
        uzytkownik: discord.Member | None = None,
        tryb: app_commands.Choice[str] | None = None,
        ile: app_commands.Range[int, 1, 8] = 5,
    ) -> None:
        member = uzytkownik or interaction.user
        if await self._visible(interaction, member) is None:
            return
        await interaction.response.defer()
        avatar = await member.display_avatar.replace(size=256, format="png").read()
        png = await self.service.badge(member.id, member.display_name, avatar, tryb.value if tryb else "recent", ile)
        e = embed()
        e.set_image(url="attachment://nintendo.png")
        link = f"{self.bot.settings.public_url}/badge/nintendo/{member.id}.png"
        e.description = f"Link do badge'a (np. do opisu na YouTube/Twitchu): {link}"
        await interaction.followup.send(embed=e, file=discord.File(io.BytesIO(png), "nintendo.png"))

    @group.command(name="ranking", description="Kto na serwerze gra najwięcej (ogólnie albo w konkretną grę)")
    @app_commands.choices(okres=PERIODS)
    @app_commands.guild_only()
    async def ranking(
        self, interaction: discord.Interaction, okres: app_commands.Choice[str] | None = None, gra: str | None = None
    ) -> None:
        period = okres.value if okres else "all"
        ids = [m.id for m in interaction.guild.members]
        rows = await self.service.leaderboard(ids, period, gra, 15)
        title_name = None
        if gra:
            found = await self.service.search_titles(ids, "", 1000)
            title_name = next((r["title_name"] for r in found if r["title_id"] == gra), gra)
        period_name = {"all": "cały czas", "week": "ostatnie 7 dni", "month": "ostatnie 30 dni"}[period]
        medals = ["🥇", "🥈", "🥉"]
        lines = [
            f"{medals[i] if i < 3 else f'`{i + 1}.`'} <@{r['user_id']}> — {format_minutes(r['minutes'])}"
            for i, r in enumerate(rows)
        ]
        title = f"🏆 Ranking Nintendo: {title_name or 'wszystkie gry'} ({period_name})"
        await interaction.response.send_message(
            embed=embed(title, "\n".join(lines) or "Brak danych. Połączcie konta: `/nintendo polacz`")
        )

    @group.command(name="gra", description="Kto na serwerze gra w daną grę")
    @app_commands.guild_only()
    async def game(self, interaction: discord.Interaction, gra: str) -> None:
        ids = [m.id for m in interaction.guild.members]
        rows = await self.service.players_of(ids, gra)
        titles = await self.service.search_titles(ids, "", 1000)
        name = next((r["title_name"] for r in titles if r["title_id"] == gra), gra)
        lines = [
            f"• <@{r['user_id']}> — {format_minutes(r['total_minutes'])} (ostatnio {format_day(r['last_played'])})"
            for r in rows
        ]
        await interaction.response.send_message(
            embed=embed(f"🎮 {name}", "\n".join(lines) or "Nikt (z widocznymi statystykami) w to nie gra.")
        )

    @group.command(name="tydzien", description="Podsumowanie tygodnia: kto w co grał")
    @app_commands.guild_only()
    async def week(self, interaction: discord.Interaction) -> None:
        e = await self.weekly_embed(interaction.guild)
        await interaction.response.send_message(embed=e or err("Brak danych z ostatniego tygodnia."))

    @ranking.autocomplete("gra")
    @game.autocomplete("gra")
    async def title_autocomplete(self, interaction: discord.Interaction, current: str):
        ids = [m.id for m in interaction.guild.members] if interaction.guild else [interaction.user.id]
        rows = await self.service.search_titles(ids, current, 25)
        return [
            app_commands.Choice(name=f"{r['title_name']} ({r['players']} os.)"[:100], value=r["title_id"]) for r in rows
        ]


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Nintendo(bot))
