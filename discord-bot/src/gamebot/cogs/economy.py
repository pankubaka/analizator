"""Economy: wallet, daily with streaks, work, transfers, shop with role items."""

import random

import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import GameBot, embed, err, is_admin, ok
from gamebot.db import Database
from gamebot.guild_config import ShopItem
from gamebot.utils import format_duration, now_ts

WORK_LINES = [
    "Złapałeś {n} Pokémonów na zlecenie profesora i zgarnąłeś",
    "Uratowałeś księżniczkę (znowu w innym zamku) i dostałeś",
    "Pomogłeś Tomowi Nookowi spłacić kredyt i odpalił Ci",
    "Wygrałeś turniej w Mario Kart na 200cc i zgarnąłeś",
    "Zebrałeś {n} gwiazdek w Galaktyce i wymieniłeś je na",
    "Posprzątałeś Hyrule z Bokoblinów i dostałeś",
    "Przetestowałeś nowe Joy-Cony (bez dryfu!) i zarobiłeś",
    "Wymalowałeś pół mapy w Splatoon i wypłacono Ci",
]


async def get_balance(db: Database, guild_id: int, user_id: int) -> int:
    return await db.fetchval("SELECT balance FROM economy WHERE guild_id=? AND user_id=?", (guild_id, user_id), 0)


async def add_balance(db: Database, guild_id: int, user_id: int, amount: int) -> int:
    await db.execute(
        "INSERT INTO economy(guild_id, user_id, balance) VALUES (?, ?, MAX(0, ?)) "
        "ON CONFLICT(guild_id, user_id) DO UPDATE SET balance = MAX(0, balance + ?)",
        (guild_id, user_id, amount, amount),
    )
    return await get_balance(db, guild_id, user_id)


async def try_spend(db: Database, guild_id: int, user_id: int, amount: int) -> bool:
    """Atomically take ``amount`` if the user can afford it."""
    assert db.conn
    cur = await db.conn.execute(
        "UPDATE economy SET balance = balance - ? WHERE guild_id=? AND user_id=? AND balance >= ?",
        (amount, guild_id, user_id, amount),
    )
    await db.conn.commit()
    return cur.rowcount == 1


class Economy(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    async def _money(self, guild_id: int, amount: int) -> str:
        cfg = (await self.bot.config(guild_id)).economy
        return f"**{amount:,}** {cfg.currency_emoji} {cfg.currency}".replace(",", " ")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        cfg = (await self.bot.config(message.guild)).economy
        if cfg.enabled and cfg.message_reward > 0 and len(message.content) >= 5:
            await add_balance(self.bot.db, message.guild.id, message.author.id, cfg.message_reward)

    @app_commands.command(name="portfel", description="Stan konta")
    @app_commands.guild_only()
    async def wallet(self, interaction: discord.Interaction, uzytkownik: discord.Member | None = None) -> None:
        member = uzytkownik or interaction.user
        balance = await get_balance(self.bot.db, interaction.guild_id, member.id)
        await interaction.response.send_message(
            embed=embed(f"Portfel: {member.display_name}", await self._money(interaction.guild_id, balance))
        )

    @app_commands.command(name="daily", description="Odbierz codzienną nagrodę (seria = bonus)")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).economy
        row = await self.bot.db.fetchone(
            "SELECT last_daily, daily_streak FROM economy WHERE guild_id=? AND user_id=?",
            (interaction.guild_id, interaction.user.id),
        )
        now = now_ts()
        last, streak = (row["last_daily"], row["daily_streak"]) if row else (0, 0)
        if now - last < 20 * 3600:
            wait = 20 * 3600 - (now - last)
            await interaction.response.send_message(
                embed=err(f"Już odebrane. Wróć za {format_duration(wait)}."), ephemeral=True
            )
            return
        streak = streak + 1 if now - last < 48 * 3600 else 1
        bonus = min(streak - 1, 10) * 0.1
        amount = int(cfg.daily_amount * (1 + bonus))
        await add_balance(self.bot.db, interaction.guild_id, interaction.user.id, amount)
        await self.bot.db.execute(
            "UPDATE economy SET last_daily=?, daily_streak=? WHERE guild_id=? AND user_id=?",
            (now, streak, interaction.guild_id, interaction.user.id),
        )
        text = f"Odebrano {await self._money(interaction.guild_id, amount)}. Seria: **{streak}** 🔥"
        if bonus:
            text += f" (bonus +{int(bonus * 100)}%)"
        await interaction.response.send_message(embed=ok(text))

    @app_commands.command(name="praca", description="Popracuj i zarób trochę monet")
    @app_commands.guild_only()
    async def work(self, interaction: discord.Interaction) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).economy
        last = await self.bot.db.fetchval(
            "SELECT last_work FROM economy WHERE guild_id=? AND user_id=?",
            (interaction.guild_id, interaction.user.id),
            0,
        )
        now = now_ts()
        cooldown = cfg.work_cooldown_minutes * 60
        if now - last < cooldown:
            await interaction.response.send_message(
                embed=err(f"Odpocznij jeszcze {format_duration(cooldown - (now - last))}."), ephemeral=True
            )
            return
        amount = random.randint(cfg.work_min, max(cfg.work_min, cfg.work_max))
        await add_balance(self.bot.db, interaction.guild_id, interaction.user.id, amount)
        await self.bot.db.execute(
            "UPDATE economy SET last_work=? WHERE guild_id=? AND user_id=?",
            (now, interaction.guild_id, interaction.user.id),
        )
        line = random.choice(WORK_LINES).format(n=random.randint(3, 40))
        await interaction.response.send_message(embed=ok(f"{line} {await self._money(interaction.guild_id, amount)}."))

    @app_commands.command(name="przelej", description="Przelej monety innej osobie")
    @app_commands.guild_only()
    async def pay(
        self, interaction: discord.Interaction, uzytkownik: discord.Member, kwota: app_commands.Range[int, 1]
    ) -> None:
        if uzytkownik.bot or uzytkownik.id == interaction.user.id:
            await interaction.response.send_message(
                embed=err("Nie można przelać do siebie ani do bota."), ephemeral=True
            )
            return
        if not await try_spend(self.bot.db, interaction.guild_id, interaction.user.id, kwota):
            await interaction.response.send_message(embed=err("Za mało środków."), ephemeral=True)
            return
        await add_balance(self.bot.db, interaction.guild_id, uzytkownik.id, kwota)
        await interaction.response.send_message(
            embed=ok(f"Przelano {await self._money(interaction.guild_id, kwota)} do {uzytkownik.mention}.")
        )

    @app_commands.command(name="bogacze", description="Najbogatsi na serwerze")
    @app_commands.guild_only()
    async def rich(self, interaction: discord.Interaction) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT user_id, balance FROM economy WHERE guild_id=? ORDER BY balance DESC LIMIT 10",
            (interaction.guild_id,),
        )
        cfg = (await self.bot.config(interaction.guild_id)).economy
        lines = [f"`{i + 1}.` <@{r['user_id']}> — {r['balance']} {cfg.currency_emoji}" for i, r in enumerate(rows)]
        await interaction.response.send_message(
            embed=embed("💰 Najbogatsi", "\n".join(lines) or "Nikt jeszcze nic nie ma.")
        )

    @app_commands.command(name="sklep", description="Co można kupić")
    @app_commands.guild_only()
    async def shop(self, interaction: discord.Interaction) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).economy
        if not cfg.shop:
            await interaction.response.send_message(
                embed=embed(
                    "🛒 Sklep",
                    "Sklep jest pusty. Administracja może dodać przedmioty: `/sklep-dodaj` albo w panelu WWW.",
                )
            )
            return
        e = embed("🛒 Sklep", "Kup: `/kup przedmiot:<nazwa>`")
        for item in cfg.shop:
            role = f" • rola <@&{item.role_id}>" if item.role_id else ""
            e.add_field(
                name=f"{item.name} — {item.price} {cfg.currency_emoji}",
                value=(item.description or "—") + role,
                inline=False,
            )
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="kup", description="Kup przedmiot ze sklepu")
    @app_commands.guild_only()
    async def buy(self, interaction: discord.Interaction, przedmiot: str) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).economy
        item = next((i for i in cfg.shop if i.name.lower() == przedmiot.lower()), None)
        if item is None:
            await interaction.response.send_message(embed=err("Nie ma takiego przedmiotu."), ephemeral=True)
            return
        member = interaction.user
        assert isinstance(member, discord.Member)
        role = interaction.guild.get_role(item.role_id) if item.role_id else None
        if role and role in member.roles:
            await interaction.response.send_message(embed=err("Już masz tę rolę."), ephemeral=True)
            return
        if not await try_spend(self.bot.db, interaction.guild_id, member.id, item.price):
            await interaction.response.send_message(embed=err("Za mało środków."), ephemeral=True)
            return
        if role:
            try:
                await member.add_roles(role, reason="Zakup w sklepie")
            except discord.HTTPException:
                await add_balance(self.bot.db, interaction.guild_id, member.id, item.price)
                await interaction.response.send_message(
                    embed=err("Nie mogę nadać roli, zwrócono pieniądze."), ephemeral=True
                )
                return
        await self.bot.db.execute(
            "INSERT INTO inventory(guild_id, user_id, item, quantity) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(guild_id, user_id, item) DO UPDATE SET quantity = quantity + 1",
            (interaction.guild_id, member.id, item.name),
        )
        await interaction.response.send_message(
            embed=ok(f"Kupiono **{item.name}** za {await self._money(interaction.guild_id, item.price)}.")
        )

    @buy.autocomplete("przedmiot")
    async def buy_autocomplete(self, interaction: discord.Interaction, current: str):
        cfg = (await self.bot.config(interaction.guild_id)).economy
        return [
            app_commands.Choice(name=f"{i.name} ({i.price})", value=i.name)
            for i in cfg.shop
            if current.lower() in i.name.lower()
        ][:25]

    @app_commands.command(name="ekwipunek", description="Twoje kupione przedmioty")
    @app_commands.guild_only()
    async def inventory(self, interaction: discord.Interaction) -> None:
        rows = await self.bot.db.fetchall(
            "SELECT item, quantity FROM inventory WHERE guild_id=? AND user_id=? AND quantity > 0",
            (interaction.guild_id, interaction.user.id),
        )
        text = "\n".join(f"• {r['item']} ×{r['quantity']}" for r in rows) or "Pusto."
        await interaction.response.send_message(embed=embed("🎒 Ekwipunek", text), ephemeral=True)

    @app_commands.command(name="sklep-dodaj", description="Dodaj przedmiot do sklepu")
    @app_commands.guild_only()
    @is_admin()
    async def shop_add(
        self,
        interaction: discord.Interaction,
        nazwa: str,
        cena: app_commands.Range[int, 1],
        rola: discord.Role | None = None,
        opis: str = "",
    ) -> None:
        config = await self.bot.config(interaction.guild_id)
        config.economy.shop = [i for i in config.economy.shop if i.name.lower() != nazwa.lower()]
        config.economy.shop.append(
            ShopItem(name=nazwa, price=cena, role_id=rola.id if rola else None, description=opis)
        )
        await self.bot.db.save_config(interaction.guild_id, config)
        await interaction.response.send_message(embed=ok(f"Dodano **{nazwa}** za {cena}."), ephemeral=True)

    @app_commands.command(name="sklep-usun", description="Usuń przedmiot ze sklepu")
    @app_commands.guild_only()
    @is_admin()
    async def shop_remove(self, interaction: discord.Interaction, nazwa: str) -> None:
        config = await self.bot.config(interaction.guild_id)
        config.economy.shop = [i for i in config.economy.shop if i.name.lower() != nazwa.lower()]
        await self.bot.db.save_config(interaction.guild_id, config)
        await interaction.response.send_message(embed=ok(f"Usunięto **{nazwa}**."), ephemeral=True)

    @app_commands.command(name="monety-daj", description="Dodaj lub zabierz monety (admin)")
    @app_commands.guild_only()
    @is_admin()
    async def give_money(self, interaction: discord.Interaction, uzytkownik: discord.Member, kwota: int) -> None:
        balance = await add_balance(self.bot.db, interaction.guild_id, uzytkownik.id, kwota)
        await interaction.response.send_message(
            embed=ok(f"{uzytkownik.mention} ma teraz {await self._money(interaction.guild_id, balance)}."),
            ephemeral=True,
        )


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Economy(bot))
