"""Self-assignable role panels (buttons or a select menu). Survive restarts via dynamic items."""

import re

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import GameBot, embed, err, is_admin, ok

ROLE_MENTION_RE = re.compile(r"<@&(\d+)>|(\d{15,21})")


async def _toggle(interaction: discord.Interaction, role_id: int) -> None:
    member = interaction.user
    assert isinstance(member, discord.Member)
    role = member.guild.get_role(role_id)
    if role is None:
        await interaction.response.send_message(embed=err("Ta rola już nie istnieje."), ephemeral=True)
        return
    try:
        if role in member.roles:
            await member.remove_roles(role, reason="Panel ról")
            text = f"Zabrano rolę {role.mention}."
        else:
            await member.add_roles(role, reason="Panel ról")
            text = f"Dodano rolę {role.mention}."
    except discord.HTTPException:
        await interaction.response.send_message(
            embed=err("Nie mogę zmienić tej roli (rola bota musi być wyżej)."), ephemeral=True
        )
        return
    await interaction.response.send_message(embed=ok(text), ephemeral=True)


class RoleButton(discord.ui.DynamicItem[discord.ui.Button], template=r"gb:role:(?P<id>\d+)"):
    def __init__(self, role_id: int, label: str = "Rola", emoji: str | None = None) -> None:
        super().__init__(
            discord.ui.Button(
                label=label, emoji=emoji, style=discord.ButtonStyle.secondary, custom_id=f"gb:role:{role_id}"
            )
        )
        self.role_id = role_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await _toggle(interaction, self.role_id)


class RoleSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"gb:rolesel:(?P<n>\d+)"):
    def __init__(self, select: discord.ui.Select) -> None:
        super().__init__(select)

    @classmethod
    async def from_custom_id(cls, interaction, item, match):  # noqa: ANN001
        return cls(item)

    async def callback(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        assert isinstance(member, discord.Member)
        offered = {int(o.value) for o in self.item.options}
        chosen = {int(v) for v in self.item.values}
        to_add = [r for rid in chosen if (r := member.guild.get_role(rid)) and r not in member.roles]
        to_remove = [r for rid in offered - chosen if (r := member.guild.get_role(rid)) and r in member.roles]
        try:
            if to_add:
                await member.add_roles(*to_add, reason="Panel ról")
            if to_remove:
                await member.remove_roles(*to_remove, reason="Panel ról")
        except discord.HTTPException:
            await interaction.response.send_message(
                embed=err("Nie mogę zmienić ról (rola bota musi być wyżej)."), ephemeral=True
            )
            return
        parts = []
        if to_add:
            parts.append("Dodano: " + ", ".join(r.mention for r in to_add))
        if to_remove:
            parts.append("Zabrano: " + ", ".join(r.mention for r in to_remove))
        await interaction.response.send_message(embed=ok("\n".join(parts) or "Bez zmian."), ephemeral=True)


class Roles(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        bot.add_dynamic_items(RoleButton, RoleSelect)

    @app_commands.command(name="role-panel", description="Wyślij panel z rolami do samodzielnego wyboru")
    @app_commands.describe(
        tytul="Nagłówek panelu",
        role="Oznacz role, np. @Zelda @Mario @Pokemon (max 25)",
        tryb="Przyciski czy rozwijane menu",
        opis="Tekst pod nagłówkiem",
    )
    @app_commands.choices(
        tryb=[app_commands.Choice(name="przyciski", value="buttons"), app_commands.Choice(name="menu", value="select")]
    )
    @app_commands.guild_only()
    @is_admin()
    async def role_panel(
        self,
        interaction: discord.Interaction,
        tytul: str,
        role: str,
        tryb: app_commands.Choice[str] | None = None,
        opis: str = "Kliknij, aby dodać lub zabrać sobie rolę.",
    ) -> None:
        guild = interaction.guild
        ids = [int(a or b) for a, b in ROLE_MENTION_RE.findall(role)]
        roles = [r for rid in dict.fromkeys(ids) if (r := guild.get_role(rid)) and not r.managed][:25]
        if not roles:
            await interaction.response.send_message(
                embed=err("Nie rozpoznałem żadnej roli. Oznacz je przez @."), ephemeral=True
            )
            return
        too_high = [r for r in roles if guild.me and r >= guild.me.top_role]
        if too_high:
            await interaction.response.send_message(
                embed=err("Te role są wyżej niż rola bota: " + ", ".join(r.mention for r in too_high)), ephemeral=True
            )
            return

        view = discord.ui.View(timeout=None)
        if tryb and tryb.value == "select":
            select = discord.ui.Select(
                custom_id=f"gb:rolesel:{interaction.id % 10**12}",
                placeholder="Wybierz role…",
                min_values=0,
                max_values=len(roles),
                options=[discord.SelectOption(label=r.name[:100], value=str(r.id)) for r in roles],
            )
            view.add_item(RoleSelect(select))
        else:
            for r in roles:
                view.add_item(RoleButton(r.id, label=r.name[:80], emoji=r.unicode_emoji))

        description = opis + "\n\n" + "\n".join(f"• {r.mention}" for r in roles)
        await interaction.channel.send(embed=embed(tytul, description), view=view)  # type: ignore[union-attr]
        await interaction.response.send_message(embed=ok("Panel ról wysłany."), ephemeral=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Roles(bot))
