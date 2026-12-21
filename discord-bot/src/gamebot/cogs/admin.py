"""Help, configuration commands and link to the web panel."""

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import GameBot, embed, err, is_admin, ok
from gamebot.config_edit import ConfigValueError, display_value, editable_fields, set_value
from gamebot.guild_config import SECTION_LABELS, GuildConfig

SECTION_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in SECTION_LABELS.items()]

HELP = {
    "🛡️ Moderacja": "`/ban` `/kick` `/wycisz` `/odcisz` `/ostrzez` `/ostrzezenia` `/usun-ostrzezenie` "
    "`/wyczysc` `/slowmode` `/zablokuj` `/odblokuj` `/sprawy`",
    "👋 Serwer": "`/role-panel` `/weryfikacja-panel` `/ticket-panel` `/ticket zamknij`",
    "⭐ Poziomy": "`/poziom` `/ranking` `/xp dodaj` `/xp ustaw`",
    "🪙 Ekonomia": "`/portfel` `/daily` `/praca` `/przelej` `/sklep` `/kup` `/ekwipunek` `/bogacze`",
    "🎲 Zabawa": "`/moneta` `/kosci` `/sloty` `/kpn` `/8ball` `/quiz`",
    "🎁 Konkursy i ankiety": "`/giveaway start` `/giveaway zakoncz` `/giveaway losuj-ponownie` `/ankieta`",
    "🎵 Muzyka": "`/graj` `/kolejka` `/pomin` `/pauza` `/wznow` `/stop` `/teraz` `/glosnosc` `/miksuj`",
    "🔔 Powiadomienia": "`/powiadomienia youtube` `/powiadomienia twitch` `/powiadomienia lista` "
    "`/powiadomienia usun` `/statystyki-kanaly`",
    "⏰ Przypomnienia i eventy": "`/przypomnij` `/przypomnienia` `/event utworz` `/event lista` `/event anuluj`",
    "🤖 AI": "oznacz bota w wiadomości, `/zapytaj` `/podsumuj`",
    "🎮 Nintendo": "`/nintendo polacz` `/nintendo profil` `/nintendo badge` `/nintendo ranking` "
    "`/nintendo gra` `/nintendo odswiez` `/nintendo prywatnosc` `/nintendo odlacz`",
    "⚙️ Administracja": "`/konfiguracja pokaz` `/konfiguracja ustaw` `/konfiguracja reset` `/panel`",
}


def _fmt(field: str, value) -> str:
    if value is None:
        return "—"
    if field.endswith("channel_id"):
        return f"<#{value}>"
    if field.endswith("role_id"):
        return f"<@&{value}>"
    if field.endswith("channel_ids") and isinstance(value, list):
        return ", ".join(f"<#{v}>" for v in value) or "—"
    if field.endswith("role_ids") and isinstance(value, list):
        return ", ".join(f"<@&{v}>" for v in value) or "—"
    text = display_value(value)
    return text if len(text) < 200 else text[:197] + "…"


class Admin(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    @app_commands.command(name="pomoc", description="Lista komend bota")
    async def help(self, interaction: discord.Interaction) -> None:
        e = embed("Komendy bota", "Wszystkie komendy działają jako slash (`/`).")
        for name, value in HELP.items():
            e.add_field(name=name, value=value, inline=False)
        e.set_footer(text=f"Panel WWW: {self.bot.settings.public_url}")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="panel", description="Link do panelu konfiguracji WWW")
    @is_admin()
    async def panel(self, interaction: discord.Interaction) -> None:
        url = f"{self.bot.settings.public_url}/guild/{interaction.guild_id}"
        await interaction.response.send_message(
            embed=embed("Panel konfiguracji", f"[Otwórz panel]({url})\nZaloguj się kontem Discord."),
            ephemeral=True,
        )

    config_group = app_commands.Group(
        name="konfiguracja", description="Ustawienia bota na tym serwerze", guild_only=True
    )

    @config_group.command(name="pokaz", description="Pokaż ustawienia sekcji")
    @app_commands.describe(sekcja="Którą sekcję pokazać")
    @app_commands.choices(sekcja=SECTION_CHOICES)
    @is_admin()
    async def show(self, interaction: discord.Interaction, sekcja: app_commands.Choice[str]) -> None:
        config = await self.bot.config(interaction.guild_id)
        section = getattr(config, sekcja.value)
        e = embed(f"Ustawienia: {sekcja.name}")
        for field in editable_fields(section):
            e.add_field(name=field, value=_fmt(field, getattr(section, field)), inline=True)
        e.set_footer(text="Zmień: /konfiguracja ustaw • listy, sklep i nagrody wygodniej w panelu WWW")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @config_group.command(name="ustaw", description="Zmień jedno ustawienie")
    @app_commands.describe(
        sekcja="Sekcja ustawień",
        pole="Nazwa pola (podpowiada się)",
        wartosc="Nowa wartość: tak/nie, liczba, #kanał, @rola, tekst, lista po przecinku, 'brak'",
    )
    @app_commands.choices(sekcja=SECTION_CHOICES)
    @is_admin()
    async def set(
        self,
        interaction: discord.Interaction,
        sekcja: app_commands.Choice[str],
        pole: str,
        wartosc: str,
    ) -> None:
        config = await self.bot.config(interaction.guild_id)
        try:
            new_config = set_value(config, sekcja.value, pole, wartosc)
        except (ConfigValueError, ValueError) as exc:
            await interaction.response.send_message(embed=err(str(exc)), ephemeral=True)
            return
        await self.bot.db.save_config(interaction.guild_id, new_config)
        value = getattr(getattr(new_config, sekcja.value), pole)
        await interaction.response.send_message(
            embed=ok(f"**{sekcja.name} → {pole}** = {_fmt(pole, value)}"), ephemeral=True
        )

    @set.autocomplete("pole")
    async def field_autocomplete(self, interaction: discord.Interaction, current: str):
        section_key = interaction.namespace.sekcja or "general"
        if section_key not in GuildConfig.model_fields:
            return []
        section = getattr(GuildConfig(), section_key)
        return [app_commands.Choice(name=f, value=f) for f in editable_fields(section) if current.lower() in f.lower()][
            :25
        ]

    @config_group.command(name="reset", description="Przywróć domyślne ustawienia sekcji")
    @app_commands.choices(sekcja=SECTION_CHOICES)
    @is_admin()
    async def reset(self, interaction: discord.Interaction, sekcja: app_commands.Choice[str]) -> None:
        config = await self.bot.config(interaction.guild_id)
        data = config.model_dump()
        data[sekcja.value] = GuildConfig().model_dump()[sekcja.value]
        await self.bot.db.save_config(interaction.guild_id, GuildConfig.model_validate(data))
        await interaction.response.send_message(
            embed=ok(f"Przywrócono domyślne ustawienia sekcji **{sekcja.name}**."), ephemeral=True
        )


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Admin(bot))
