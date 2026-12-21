"""Event log: messages, members, roles, nicknames, voice, bans."""

import discord
from discord.ext import commands

from gamebot.bot import COLOR_ERR, COLOR_OK, COLOR_WARN, GameBot, embed


class Logs(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return
        e = embed("🗑️ Usunięta wiadomość", message.content[:3500] or "*(brak treści)*", COLOR_ERR)
        e.add_field(name="Autor", value=f"{message.author.mention} (`{message.author.id}`)")
        e.add_field(name="Kanał", value=message.channel.mention)  # type: ignore[union-attr]
        if message.attachments:
            e.add_field(name="Załączniki", value="\n".join(a.filename for a in message.attachments), inline=False)
        await self.bot.send_log(message.guild, "messages", e)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list[discord.Message]) -> None:
        if not messages or messages[0].guild is None:
            return
        channel = messages[0].channel
        e = embed("🗑️ Masowe usunięcie", f"Usunięto {len(messages)} wiadomości w {channel.mention}", COLOR_ERR)  # type: ignore[union-attr]
        await self.bot.send_log(messages[0].guild, "messages", e)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if after.guild is None or after.author.bot or before.content == after.content:
            return
        e = embed("✏️ Edytowana wiadomość", color=COLOR_WARN)
        e.add_field(name="Przed", value=before.content[:1000] or "—", inline=False)
        e.add_field(name="Po", value=after.content[:1000] or "—", inline=False)
        e.add_field(name="Autor", value=after.author.mention)
        e.add_field(name="Kanał", value=f"[{after.channel}]({after.jump_url})")
        await self.bot.send_log(after.guild, "messages", e)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        e = embed("📥 Dołączył(a)", f"{member.mention} `{member}`", COLOR_OK)
        e.add_field(name="Konto założone", value=f"<t:{int(member.created_at.timestamp())}:R>")
        e.set_thumbnail(url=member.display_avatar.url)
        await self.bot.send_log(member.guild, "members", e)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        roles = ", ".join(r.mention for r in member.roles[1:]) or "—"
        e = embed("📤 Wyszedł/wyszła", f"{member.mention} `{member}`", COLOR_ERR)
        e.add_field(name="Role", value=roles[:1000])
        await self.bot.send_log(member.guild, "members", e)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if before.nick != after.nick:
            e = embed("📝 Zmiana pseudonimu", f"{after.mention}: `{before.nick}` → `{after.nick}`")
            await self.bot.send_log(after.guild, "members", e)
        added = set(after.roles) - set(before.roles)
        removed = set(before.roles) - set(after.roles)
        if added or removed:
            e = embed("🎭 Zmiana ról", after.mention)
            if added:
                e.add_field(name="Dodane", value=", ".join(r.mention for r in added))
            if removed:
                e.add_field(name="Zabrane", value=", ".join(r.mention for r in removed))
            await self.bot.send_log(after.guild, "roles", e)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        if before.channel == after.channel:
            return
        if before.channel is None:
            text = f"🔊 {member.mention} wszedł na {after.channel.mention}"  # type: ignore[union-attr]
        elif after.channel is None:
            text = f"🔇 {member.mention} wyszedł z {before.channel.mention}"
        else:
            text = f"🔁 {member.mention}: {before.channel.mention} → {after.channel.mention}"
        await self.bot.send_log(member.guild, "voice", embed(description=text))

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        await self.bot.send_log(guild, "moderation", embed("🔨 Ban", f"{user.mention} `{user}`", COLOR_ERR))

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        await self.bot.send_log(guild, "moderation", embed("♻️ Unban", f"{user.mention} `{user}`", COLOR_OK))


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Logs(bot))
