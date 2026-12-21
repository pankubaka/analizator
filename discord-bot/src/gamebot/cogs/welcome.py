"""Welcome/goodbye messages with an image card, auto roles and verification."""

import io
import random
import string

import discord
from discord import app_commands
from discord.ext import commands

from gamebot import images
from gamebot.bot import COLOR_OK, GameBot, embed, err, is_admin, ok
from gamebot.utils import render_template


def _values(member: discord.Member) -> dict:
    return {
        "user": member.mention,
        "name": member.display_name,
        "server": member.guild.name,
        "count": member.guild.member_count or 0,
    }


async def _grant_verified(interaction: discord.Interaction) -> None:
    bot: GameBot = interaction.client  # type: ignore[assignment]
    member = interaction.user
    assert isinstance(member, discord.Member)
    cfg = (await bot.config(member.guild)).verification
    role = member.guild.get_role(cfg.role_id) if cfg.role_id else None
    if role is None:
        await interaction.response.send_message(
            embed=err("Weryfikacja nie ma ustawionej roli. Daj znać administracji."), ephemeral=True
        )
        return
    if role in member.roles:
        await interaction.response.send_message(embed=ok("Już jesteś zweryfikowany(-a)!"), ephemeral=True)
        return
    try:
        await member.add_roles(role, reason="Weryfikacja")
    except discord.HTTPException:
        await interaction.response.send_message(
            embed=err("Nie mogę nadać roli. Rola bota musi być wyżej."), ephemeral=True
        )
        return
    await interaction.response.send_message(embed=ok("Weryfikacja zakończona. Miłej zabawy! 🎮"), ephemeral=True)


class CaptchaModal(discord.ui.Modal, title="Weryfikacja"):
    def __init__(self, code: str):
        super().__init__()
        self.code = code
        self.answer = discord.ui.TextInput(
            label=f"Przepisz kod: {' '.join(code)}", min_length=len(code), max_length=len(code) + 4
        )
        self.add_item(self.answer)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if self.answer.value.replace(" ", "").upper() != self.code:
            await interaction.response.send_message(embed=err("Zły kod. Spróbuj jeszcze raz."), ephemeral=True)
            return
        await _grant_verified(interaction)


class VerifyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:verify"):
    def __init__(self) -> None:
        super().__init__(
            discord.ui.Button(
                label="Zweryfikuj się", emoji="✅", style=discord.ButtonStyle.success, custom_id="gb:verify"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls()

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: GameBot = interaction.client  # type: ignore[assignment]
        cfg = (await bot.config(interaction.guild_id)).verification
        if cfg.mode == "captcha":
            code = "".join(random.choices(string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789", k=5))
            await interaction.response.send_modal(CaptchaModal(code))
        else:
            await _grant_verified(interaction)


class Welcome(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(VerifyButton)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        cfg = await self.bot.config(member.guild)
        w = cfg.welcome

        roles = [r for rid in w.auto_role_ids if (r := member.guild.get_role(rid))]
        if roles:
            try:
                await member.add_roles(*roles, reason="Autorole")
            except discord.HTTPException:
                pass

        if w.enabled and w.channel_id and (channel := member.guild.get_channel(w.channel_id)):
            text = render_template(w.message, **_values(member))
            avatar = await member.display_avatar.replace(size=256, format="png").read()
            card = images.welcome_card(member.display_name, member.guild.name, member.guild.member_count or 0, avatar)
            e = embed(description=text, color=COLOR_OK)
            e.set_image(url="attachment://powitanie.png")
            try:
                await channel.send(
                    content=member.mention, embed=e, file=discord.File(io.BytesIO(card), "powitanie.png")
                )
            except discord.HTTPException:
                pass

        if w.dm_message:
            try:
                await member.send(render_template(w.dm_message, **_values(member)))
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        w = (await self.bot.config(member.guild)).welcome
        channel_id = w.goodbye_channel_id or w.channel_id
        if not w.goodbye_enabled or not channel_id:
            return
        channel = member.guild.get_channel(channel_id)
        if isinstance(channel, discord.TextChannel):
            try:
                await channel.send(embed=embed(description=render_template(w.goodbye_message, **_values(member))))
            except discord.HTTPException:
                pass

    @app_commands.command(name="weryfikacja-panel", description="Wyślij wiadomość z przyciskiem weryfikacji")
    @app_commands.describe(rola="Rola nadawana po weryfikacji", tryb="Sam przycisk albo przycisk + kod")
    @app_commands.choices(
        tryb=[
            app_commands.Choice(name="przycisk", value="button"),
            app_commands.Choice(name="kod (captcha)", value="captcha"),
        ]
    )
    @app_commands.guild_only()
    @is_admin()
    async def verification_panel(
        self, interaction: discord.Interaction, rola: discord.Role, tryb: app_commands.Choice[str] | None = None
    ) -> None:
        config = await self.bot.config(interaction.guild_id)
        config.verification.enabled = True
        config.verification.role_id = rola.id
        config.verification.channel_id = interaction.channel_id
        if tryb:
            config.verification.mode = tryb.value
        await self.bot.db.save_config(interaction.guild_id, config)
        view = discord.ui.View(timeout=None)
        view.add_item(VerifyButton())
        await interaction.channel.send(embed=embed("🔐 Weryfikacja", config.verification.message), view=view)  # type: ignore[union-attr]
        await interaction.response.send_message(
            embed=ok(
                f"Panel wysłany. Po weryfikacji użytkownik dostanie {rola.mention}.\n"
                "Pamiętaj, żeby odebrać roli @everyone dostęp do kanałów, które mają być widoczne dopiero po weryfikacji."
            ),
            ephemeral=True,
        )

    @app_commands.command(name="powitanie-test", description="Pokaż, jak wygląda powitanie")
    @app_commands.guild_only()
    @is_admin()
    async def test_welcome(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        assert isinstance(member, discord.Member)
        w = (await self.bot.config(member.guild)).welcome
        avatar = await member.display_avatar.replace(size=256, format="png").read()
        card = images.welcome_card(member.display_name, member.guild.name, member.guild.member_count or 0, avatar)
        e = embed(description=render_template(w.message, **_values(member)), color=COLOR_OK)
        e.set_image(url="attachment://powitanie.png")
        await interaction.response.send_message(
            embed=e, file=discord.File(io.BytesIO(card), "powitanie.png"), ephemeral=True
        )


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Welcome(bot))
