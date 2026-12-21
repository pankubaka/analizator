"""Music player: YouTube/SoundCloud via yt-dlp, Spotify links resolved to a YouTube search."""

import asyncio
import logging
import random
import re
from collections import deque
from dataclasses import dataclass

import discord
import httpx
import yt_dlp
from discord import app_commands
from discord.ext import commands

from gamebot.bot import GameBot, embed, err, member_is_mod, ok

log = logging.getLogger(__name__)

YDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": False,
    "playlistend": 50,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "extract_flat": "in_playlist",
    "source_address": "0.0.0.0",
}
FFMPEG_OPTS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}
SPOTIFY_RE = re.compile(r"https?://open\.spotify\.com/(?:intl-\w+/)?(track|album|playlist)/\w+")


@dataclass
class Track:
    title: str
    url: str  # page URL (re-resolved right before playing, stream URLs expire)
    duration: int | None
    requester_id: int
    thumbnail: str | None = None

    @property
    def length(self) -> str:
        if not self.duration:
            return "?"
        m, s = divmod(int(self.duration), 60)
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class GuildPlayer:
    def __init__(self, volume: int):
        self.queue: deque[Track] = deque()
        self.current: Track | None = None
        self.volume = volume / 100
        self.loop_track = False
        self.text_channel: discord.abc.Messageable | None = None


def _extract(query: str) -> dict:
    with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
        return ydl.extract_info(query, download=False)


def _stream_url(page_url: str) -> str:
    opts = {**YDL_OPTS, "noplaylist": True, "extract_flat": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(page_url, download=False)
        if "entries" in info:
            info = info["entries"][0]
        return info["url"]


class Music(commands.Cog):
    def __init__(self, bot: GameBot):
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}

    async def player(self, guild: discord.Guild) -> GuildPlayer:
        if guild.id not in self.players:
            cfg = (await self.bot.config(guild)).music
            self.players[guild.id] = GuildPlayer(cfg.default_volume)
        return self.players[guild.id]

    async def resolve(self, query: str, requester: int) -> list[Track]:
        spotify = SPOTIFY_RE.match(query)
        if spotify:
            # Spotify streams can't be played; look up the title and search YouTube for it.
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get("https://open.spotify.com/oembed", params={"url": query})
            title = resp.json().get("title") if resp.status_code == 200 else None
            if not title:
                return []
            query = f"ytsearch1:{title}"
        elif not query.startswith(("http://", "https://")):
            query = f"ytsearch1:{query}"

        info = await asyncio.to_thread(_extract, query)
        entries = info.get("entries") if "entries" in info else [info]
        tracks = []
        for entry in entries or []:
            if not entry:
                continue
            url = entry.get("webpage_url") or entry.get("url")
            if url and not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={url}"
            thumbs = entry.get("thumbnails") or []
            tracks.append(
                Track(
                    title=entry.get("title") or "Nieznany utwór",
                    url=url,
                    duration=entry.get("duration"),
                    requester_id=requester,
                    thumbnail=entry.get("thumbnail") or (thumbs[-1]["url"] if thumbs else None),
                )
            )
        return tracks

    def _play_next(self, guild: discord.Guild) -> None:
        asyncio.run_coroutine_threadsafe(self._advance(guild), self.bot.loop)

    async def _advance(self, guild: discord.Guild) -> None:
        state = await self.player(guild)
        vc = guild.voice_client
        if not isinstance(vc, discord.VoiceClient) or not vc.is_connected():
            return
        if state.loop_track and state.current:
            track = state.current
        elif state.queue:
            track = state.queue.popleft()
        else:
            state.current = None
            return
        state.current = track
        try:
            stream = await asyncio.to_thread(_stream_url, track.url)
        except Exception:  # yt-dlp raises many error types
            log.exception("Cannot resolve stream for %s", track.url)
            if state.text_channel:
                await state.text_channel.send(embed=err(f"Nie udało się odtworzyć **{track.title}**, pomijam."))
            state.loop_track = False
            await self._advance(guild)
            return
        source = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(stream, **FFMPEG_OPTS), volume=state.volume)
        vc.play(source, after=lambda e: self._play_next(guild))
        if state.text_channel and not state.loop_track:
            e = embed(
                "🎵 Teraz gra",
                f"[{track.title}]({track.url})\nDługość: {track.length} • dodał(a) <@{track.requester_id}>",
            )
            if track.thumbnail:
                e.set_thumbnail(url=track.thumbnail)
            try:
                await state.text_channel.send(embed=e)
            except discord.HTTPException:
                pass

    async def _check_dj(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        assert isinstance(member, discord.Member)
        cfg = (await self.bot.config(member.guild)).music
        if not cfg.enabled:
            await interaction.response.send_message(embed=err("Muzyka jest wyłączona na tym serwerze."), ephemeral=True)
            return False
        if cfg.dj_role_id and not member.get_role(cfg.dj_role_id) and not await member_is_mod(self.bot, member):
            await interaction.response.send_message(
                embed=err(f"Potrzebujesz roli <@&{cfg.dj_role_id}>."), ephemeral=True
            )
            return False
        vc = member.guild.voice_client
        if vc and (not member.voice or member.voice.channel != vc.channel):
            await interaction.response.send_message(
                embed=err("Musisz być na tym samym kanale głosowym co bot."), ephemeral=True
            )
            return False
        return True

    @app_commands.command(
        name="graj", description="Odtwórz utwór lub playlistę (nazwa albo link YouTube/SoundCloud/Spotify)"
    )
    @app_commands.guild_only()
    async def play(self, interaction: discord.Interaction, utwor: str) -> None:
        member = interaction.user
        assert isinstance(member, discord.Member)
        if not member.voice or not member.voice.channel:
            await interaction.response.send_message(embed=err("Najpierw wejdź na kanał głosowy."), ephemeral=True)
            return
        if not await self._check_dj(interaction):
            return
        await interaction.response.defer()
        try:
            tracks = await self.resolve(utwor, member.id)
        except Exception:
            log.exception("yt-dlp failed for %s", utwor)
            tracks = []
        if not tracks:
            await interaction.followup.send(embed=err("Nic nie znalazłem albo serwis zablokował pobieranie."))
            return

        state = await self.player(member.guild)
        state.text_channel = interaction.channel  # type: ignore[assignment]
        cfg = (await self.bot.config(member.guild)).music
        space = max(0, cfg.max_queue - len(state.queue))
        state.queue.extend(tracks[:space])

        vc = member.guild.voice_client
        if vc is None:
            vc = await member.voice.channel.connect(self_deaf=True)
        if len(tracks) == 1:
            await interaction.followup.send(embed=ok(f"Dodano do kolejki: **{tracks[0].title}** ({tracks[0].length})"))
        else:
            await interaction.followup.send(embed=ok(f"Dodano {min(len(tracks), space)} utworów do kolejki."))
        if isinstance(vc, discord.VoiceClient) and not vc.is_playing() and not vc.is_paused():
            await self._advance(member.guild)

    @app_commands.command(name="kolejka", description="Pokaż kolejkę")
    @app_commands.guild_only()
    async def queue(self, interaction: discord.Interaction) -> None:
        state = await self.player(interaction.guild)
        lines = []
        if state.current:
            lines.append(f"▶️ **{state.current.title}** ({state.current.length})" + (" 🔂" if state.loop_track else ""))
        for i, t in enumerate(list(state.queue)[:15], start=1):
            lines.append(f"`{i}.` {t.title} ({t.length})")
        if len(state.queue) > 15:
            lines.append(f"…i {len(state.queue) - 15} więcej")
        await interaction.response.send_message(embed=embed("🎶 Kolejka", "\n".join(lines) or "Kolejka jest pusta."))

    @app_commands.command(name="teraz", description="Co teraz gra")
    @app_commands.guild_only()
    async def now_playing(self, interaction: discord.Interaction) -> None:
        state = await self.player(interaction.guild)
        if not state.current:
            await interaction.response.send_message(embed=err("Nic nie gra."), ephemeral=True)
            return
        t = state.current
        await interaction.response.send_message(
            embed=embed("🎵 Teraz gra", f"[{t.title}]({t.url}) ({t.length})\nDodał(a): <@{t.requester_id}>")
        )

    @app_commands.command(name="pomin", description="Pomiń utwór")
    @app_commands.guild_only()
    async def skip(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        vc = interaction.guild.voice_client
        if not isinstance(vc, discord.VoiceClient) or not (vc.is_playing() or vc.is_paused()):
            await interaction.response.send_message(embed=err("Nic nie gra."), ephemeral=True)
            return
        (await self.player(interaction.guild)).loop_track = False
        vc.stop()  # triggers the after-callback which plays the next track
        await interaction.response.send_message(embed=ok("Pominięto ⏭️"))

    @app_commands.command(name="pauza", description="Wstrzymaj odtwarzanie")
    @app_commands.guild_only()
    async def pause(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        vc = interaction.guild.voice_client
        if isinstance(vc, discord.VoiceClient) and vc.is_playing():
            vc.pause()
            await interaction.response.send_message(embed=ok("Pauza ⏸️"))
        else:
            await interaction.response.send_message(embed=err("Nic nie gra."), ephemeral=True)

    @app_commands.command(name="wznow", description="Wznów odtwarzanie")
    @app_commands.guild_only()
    async def resume(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        vc = interaction.guild.voice_client
        if isinstance(vc, discord.VoiceClient) and vc.is_paused():
            vc.resume()
            await interaction.response.send_message(embed=ok("Gramy dalej ▶️"))
        else:
            await interaction.response.send_message(embed=err("Nic nie jest wstrzymane."), ephemeral=True)

    @app_commands.command(name="stop", description="Zatrzymaj muzykę i wyczyść kolejkę")
    @app_commands.guild_only()
    async def stop(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        state = await self.player(interaction.guild)
        state.queue.clear()
        state.current = None
        state.loop_track = False
        if interaction.guild.voice_client:
            await interaction.guild.voice_client.disconnect(force=True)
        await interaction.response.send_message(embed=ok("Zatrzymano i wyczyszczono kolejkę ⏹️"))

    @app_commands.command(name="glosnosc", description="Ustaw głośność 1-150%")
    @app_commands.guild_only()
    async def volume(self, interaction: discord.Interaction, procent: app_commands.Range[int, 1, 150]) -> None:
        if not await self._check_dj(interaction):
            return
        state = await self.player(interaction.guild)
        state.volume = procent / 100
        vc = interaction.guild.voice_client
        if isinstance(vc, discord.VoiceClient) and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = state.volume
        await interaction.response.send_message(embed=ok(f"Głośność: {procent}% 🔊"))

    @app_commands.command(name="miksuj", description="Przetasuj kolejkę")
    @app_commands.guild_only()
    async def shuffle(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        state = await self.player(interaction.guild)
        items = list(state.queue)
        random.shuffle(items)
        state.queue = deque(items)
        await interaction.response.send_message(embed=ok("Kolejka przetasowana 🔀"))

    @app_commands.command(name="zapetl", description="Zapętl bieżący utwór (włącz/wyłącz)")
    @app_commands.guild_only()
    async def loop(self, interaction: discord.Interaction) -> None:
        if not await self._check_dj(interaction):
            return
        state = await self.player(interaction.guild)
        state.loop_track = not state.loop_track
        await interaction.response.send_message(
            embed=ok("Zapętlenie włączone 🔂" if state.loop_track else "Zapętlenie wyłączone")
        )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        vc = member.guild.voice_client
        if vc is None or before.channel != vc.channel:
            return
        # Leave when everyone else left; wait a moment in case they come back.
        if all(m.bot for m in vc.channel.members):
            await asyncio.sleep(120)
            if vc.is_connected() and all(m.bot for m in vc.channel.members):
                state = await self.player(member.guild)
                state.queue.clear()
                state.current = None
                await vc.disconnect(force=True)


async def setup(bot: GameBot) -> None:
    await bot.add_cog(Music(bot))
