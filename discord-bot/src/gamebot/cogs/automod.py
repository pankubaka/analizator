"""Automod: spam, invites, links, bad words, mass mentions, caps."""

import discord
from discord.ext import commands

from gamebot.automod_rules import SpamTracker, Violation, check_content
from gamebot.bot import COLOR_WARN, GameBot, embed, member_is_mod


class Automod(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.spam = SpamTracker()

    async def _exempt(self, message: discord.Message) -> bool:
        member = message.author
        if not isinstance(member, discord.Member):
            return True
        cfg = (await self.bot.config(message.guild)).automod
        if message.channel.id in cfg.exempt_channel_ids:
            return True
        if any(role.id in cfg.exempt_role_ids for role in member.roles):
            return True
        return await member_is_mod(self.bot, member)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        await self.inspect(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if before.content != after.content:
            await self.inspect(after, count_spam=False)

    async def inspect(self, message: discord.Message, count_spam: bool = True) -> None:
        if message.author.bot or message.guild is None:
            return
        cfg = (await self.bot.config(message.guild)).automod
        if not cfg.enabled or await self._exempt(message):
            return

        violation = check_content(message.content, len(message.mentions) + len(message.role_mentions), cfg)
        if violation is None and count_spam and cfg.anti_spam:
            if self.spam.hit(message.guild.id, message.author.id, cfg.spam_messages, cfg.spam_seconds):
                violation = Violation("spam", "spam (za dużo wiadomości w krótkim czasie)")
        if violation:
            await self.punish(message, violation)

    async def punish(self, message: discord.Message, violation: Violation) -> None:
        member = message.author
        assert isinstance(member, discord.Member)
        try:
            if violation.rule == "spam":
                await message.channel.purge(limit=20, check=lambda m: m.author.id == member.id, bulk=True)
            else:
                await message.delete()
        except discord.HTTPException:
            pass

        try:
            await message.channel.send(
                embed=embed(description=f"⚠️ {member.mention}, {violation.reason}.", color=COLOR_WARN),
                delete_after=8,
            )
        except discord.HTTPException:
            pass

        log = embed("Automod", color=COLOR_WARN)
        log.add_field(name="Użytkownik", value=f"{member.mention} (`{member.id}`)")
        log.add_field(name="Kanał", value=message.channel.mention)  # type: ignore[union-attr]
        log.add_field(name="Reguła", value=violation.reason, inline=False)
        if message.content:
            log.add_field(name="Treść", value=message.content[:1000], inline=False)
        await self.bot.send_log(message.guild, "moderation", log)

        cfg = (await self.bot.config(message.guild)).automod
        moderation = self.bot.get_cog("Moderation")
        # Caps alone only gets the message removed; everything else counts towards escalation.
        if cfg.warn_on_violation and violation.rule != "caps" and moderation and message.guild.me:
            await moderation.add_warning(member, message.guild.me, f"Automod: {violation.reason}")


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Automod(bot))
