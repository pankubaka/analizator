"""Claude-powered chat (mention the bot), questions and channel summaries."""

import logging
from datetime import UTC, datetime

import anthropic
import discord
from discord import app_commands
from discord.ext import commands

from gamebot.bot import GameBot, embed, err
from gamebot.utils import chunk_text

log = logging.getLogger(__name__)

SUMMARY_PROMPT = (
    "Podsumuj po polsku poniższą rozmowę z kanału Discord. Wypunktuj najważniejsze tematy, ustalenia "
    "i otwarte pytania, podając kto co zaproponował. Bądź zwięzły (max ~12 punktów). Nie wymyślaj niczego, "
    "czego nie ma w rozmowie."
)


class AI(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        key = bot.settings.anthropic_api_key
        self.client = anthropic.AsyncAnthropic(api_key=key) if key else None

    async def cog_unload(self) -> None:
        if self.client:
            await self.client.close()

    async def _within_limit(self, guild_id: int, user_id: int) -> bool:
        cfg = (await self.bot.config(guild_id)).ai
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        used = await self.bot.db.fetchval(
            "SELECT count FROM ai_usage WHERE guild_id=? AND user_id=? AND day=?", (guild_id, user_id, day), 0
        )
        if cfg.daily_limit_per_user and used >= cfg.daily_limit_per_user:
            return False
        await self.bot.db.execute(
            "INSERT INTO ai_usage(guild_id, user_id, day, count) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(guild_id, user_id, day) DO UPDATE SET count = count + 1",
            (guild_id, user_id, day),
        )
        return True

    async def ask(self, system: str, messages: list[dict], max_tokens: int = 2000) -> str:
        assert self.client
        try:
            response = await self.client.beta.messages.create(
                model=self.bot.settings.ai_model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_config={"effort": "low"},  # chat replies: fast and cheap
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.RateLimitError:
            return "Za dużo pytań naraz, spróbuj za chwilę."
        except anthropic.APIStatusError as exc:
            log.warning("Claude API error %s: %s", exc.status_code, exc.message)
            return "AI jest chwilowo niedostępne."
        except anthropic.APIConnectionError:
            return "Nie mogę połączyć się z AI."
        if response.stop_reason == "refusal":
            return "Na to nie odpowiem. Spróbuj zapytać inaczej."
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        return text or "Hmm, nie mam odpowiedzi."

    async def _system(self, guild: discord.Guild) -> str:
        cfg = (await self.bot.config(guild)).ai
        return f"{cfg.persona}\nSerwer: {guild.name}. Odpowiadasz w Discordzie: używaj Markdown oszczędnie, max ~1500 znaków."

    def _available(self) -> bool:
        return self.client is not None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or self.bot.user is None:
            return
        if self.bot.user not in message.mentions or not self._available():
            return
        cfg = (await self.bot.config(message.guild)).ai
        if not cfg.enabled or not cfg.reply_on_mention:
            return
        if cfg.allowed_channel_ids and message.channel.id not in cfg.allowed_channel_ids:
            return
        if not await self._within_limit(message.guild.id, message.author.id):
            await message.reply("Na dziś wyczerpałeś limit pytań do AI. Wróć jutro! 🌙", mention_author=False)
            return

        # Recent channel context so the bot can follow the conversation.
        history = [m async for m in message.channel.history(limit=12, before=message)]
        context = "\n".join(
            f"{m.author.display_name}: {m.clean_content[:300]}" for m in reversed(history) if m.clean_content
        )
        question = message.clean_content.replace(f"@{self.bot.user.display_name}", "").strip()
        prompt = (
            f"Ostatnie wiadomości na kanale (kontekst):\n{context}\n\n"
            f"{message.author.display_name} pyta Ciebie: {question or '(samo oznaczenie)'}"
        )
        async with message.channel.typing():
            answer = await self.ask(await self._system(message.guild), [{"role": "user", "content": prompt}], 1500)
        for i, chunk in enumerate(chunk_text(answer)):
            if i == 0:
                await message.reply(chunk, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
            else:
                await message.channel.send(chunk, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="zapytaj", description="Zadaj pytanie AI")
    @app_commands.guild_only()
    async def ask_command(self, interaction: discord.Interaction, pytanie: str) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).ai
        if not self._available() or not cfg.enabled:
            await interaction.response.send_message(
                embed=err("AI nie jest skonfigurowane (brak ANTHROPIC_API_KEY)."), ephemeral=True
            )
            return
        if not await self._within_limit(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(embed=err("Dzienny limit pytań wyczerpany."), ephemeral=True)
            return
        await interaction.response.defer()
        answer = await self.ask(await self._system(interaction.guild), [{"role": "user", "content": pytanie}])
        e = embed(description=answer[:4000])
        e.set_author(name=f"{interaction.user.display_name} pyta: {pytanie[:200]}")
        await interaction.followup.send(embed=e)

    @app_commands.command(name="podsumuj", description="AI streszcza ostatnie wiadomości z kanału")
    @app_commands.describe(ilosc="Ile ostatnich wiadomości (20-500)")
    @app_commands.guild_only()
    async def summarize(self, interaction: discord.Interaction, ilosc: app_commands.Range[int, 20, 500] = 100) -> None:
        cfg = (await self.bot.config(interaction.guild_id)).ai
        if not self._available() or not cfg.enabled:
            await interaction.response.send_message(
                embed=err("AI nie jest skonfigurowane (brak ANTHROPIC_API_KEY)."), ephemeral=True
            )
            return
        if not await self._within_limit(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(embed=err("Dzienny limit pytań wyczerpany."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        messages = [m async for m in interaction.channel.history(limit=ilosc)]  # type: ignore[union-attr]
        transcript = "\n".join(
            f"[{m.created_at:%d.%m %H:%M}] {m.author.display_name}: {m.clean_content[:500]}"
            for m in reversed(messages)
            if m.clean_content and not m.author.bot
        )
        if not transcript:
            await interaction.followup.send(embed=err("Brak wiadomości do podsumowania."))
            return
        summary = await self.ask(SUMMARY_PROMPT, [{"role": "user", "content": transcript}], 3000)
        await interaction.followup.send(
            embed=embed(f"📝 Podsumowanie ostatnich {len(messages)} wiadomości", summary[:4000])
        )


async def setup(bot: GameBot) -> None:
    await bot.add_cog(AI(bot))
