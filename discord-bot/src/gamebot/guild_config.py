"""Per-guild configuration, stored as one JSON document per guild.

Every module reads its section from here. The web panel and the `/konfiguracja`
commands both edit the same model, so there is a single source of truth.
"""

from pydantic import BaseModel, Field


class GeneralConfig(BaseModel):
    admin_role: str = "admin"
    moderator_role: str = ""


class ModerationConfig(BaseModel):
    enabled: bool = True
    # Number of active warnings -> automatic punishment.
    warn_timeout_at: int = 3
    warn_timeout_minutes: int = 60
    warn_kick_at: int = 5
    warn_ban_at: int = 7
    dm_on_punish: bool = True


class AutomodConfig(BaseModel):
    enabled: bool = True
    anti_spam: bool = True
    spam_messages: int = 6
    spam_seconds: int = 5
    block_invites: bool = True
    block_links: bool = False
    allowed_domains: list[str] = Field(
        default_factory=lambda: [
            "youtube.com",
            "youtu.be",
            "twitch.tv",
            "nintendo.com",
            "tenor.com",
            "giphy.com",
        ]
    )
    bad_words: list[str] = Field(default_factory=list)
    max_mentions: int = 5
    caps_ratio: float = 0.8
    caps_min_length: int = 12
    exempt_role_ids: list[int] = Field(default_factory=list)
    exempt_channel_ids: list[int] = Field(default_factory=list)
    # Warning given automatically on each violation.
    warn_on_violation: bool = True


class LogsConfig(BaseModel):
    channel_id: int | None = None
    messages: bool = True
    members: bool = True
    moderation: bool = True
    voice: bool = True
    roles: bool = True


class WelcomeConfig(BaseModel):
    enabled: bool = True
    channel_id: int | None = None
    message: str = "Hej {user}, witaj na **{server}**! Jesteś naszym {count}. członkiem. 🎮"
    goodbye_enabled: bool = True
    goodbye_channel_id: int | None = None
    goodbye_message: str = "**{name}** opuścił(a) serwer. Do zobaczenia!"
    dm_message: str = ""
    auto_role_ids: list[int] = Field(default_factory=list)


class VerificationConfig(BaseModel):
    enabled: bool = False
    channel_id: int | None = None
    role_id: int | None = None
    message: str = "Kliknij przycisk poniżej, aby potwierdzić, że nie jesteś botem i odblokować serwer."
    # "button" = one click, "captcha" = type a code from a modal.
    mode: str = "button"


class TicketsConfig(BaseModel):
    enabled: bool = True
    category_id: int | None = None
    staff_role_ids: list[int] = Field(default_factory=list)
    transcript_channel_id: int | None = None
    open_message: str = "Dzięki za zgłoszenie, {user}! Opisz dokładnie swoją sprawę, a ktoś z ekipy zaraz odpisze."
    max_open_per_user: int = 1


class LevelReward(BaseModel):
    level: int
    role_id: int


class LevelsConfig(BaseModel):
    enabled: bool = True
    xp_min: int = 15
    xp_max: int = 25
    cooldown_seconds: int = 60
    voice_xp_per_minute: int = 5
    announce_channel_id: int | None = None
    announce_message: str = "🎉 {user} wbija **poziom {level}**!"
    rewards: list[LevelReward] = Field(default_factory=list)
    stack_rewards: bool = True
    no_xp_channel_ids: list[int] = Field(default_factory=list)


class ShopItem(BaseModel):
    name: str
    price: int
    role_id: int | None = None
    description: str = ""


class EconomyConfig(BaseModel):
    enabled: bool = True
    currency: str = "monet"
    currency_emoji: str = "🪙"
    daily_amount: int = 200
    work_min: int = 50
    work_max: int = 150
    work_cooldown_minutes: int = 60
    message_reward: int = 1
    shop: list[ShopItem] = Field(default_factory=list)


class MusicConfig(BaseModel):
    enabled: bool = True
    dj_role_id: int | None = None
    max_queue: int = 100
    default_volume: int = 50


class YouTubeFeed(BaseModel):
    channel_id: str
    discord_channel_id: int
    message: str = "📺 Nowy film na kanale **{author}**: **{title}**\n{url}"
    ping_role_id: int | None = None


class TwitchFeed(BaseModel):
    login: str
    discord_channel_id: int
    message: str = "🔴 **{name}** nadaje na żywo: **{title}** ({game})\n{url}"
    ping_role_id: int | None = None


class NotificationsConfig(BaseModel):
    youtube: list[YouTubeFeed] = Field(default_factory=list)
    twitch: list[TwitchFeed] = Field(default_factory=list)


class StatsChannelsConfig(BaseModel):
    enabled: bool = False
    members_channel_id: int | None = None
    members_template: str = "👥 Członkowie: {count}"
    online_channel_id: int | None = None
    online_template: str = "🟢 Online: {count}"
    boosts_channel_id: int | None = None
    boosts_template: str = "🚀 Boosty: {count}"
    youtube_channel_id: int | None = None
    youtube_template: str = "📺 Subskrypcje: {count}"
    youtube_source_channel: str = ""


class AIConfig(BaseModel):
    enabled: bool = True
    reply_on_mention: bool = True
    allowed_channel_ids: list[int] = Field(default_factory=list)
    persona: str = (
        "Jesteś przyjaznym botem społeczności gamingowej kanału o Nintendo. Odpowiadasz po polsku, "
        "krótko i z humorem, ale rzeczowo. Nie zmyślasz faktów; gdy czegoś nie wiesz, mówisz to."
    )
    daily_limit_per_user: int = 30


class NintendoConfig(BaseModel):
    enabled: bool = True
    announce_channel_id: int | None = None
    # Weekly digest of who played what.
    weekly_summary: bool = True


class EventsConfig(BaseModel):
    channel_id: int | None = None
    remind_minutes_before: int = 30


class GuildConfig(BaseModel):
    general: GeneralConfig = Field(default_factory=GeneralConfig)
    moderation: ModerationConfig = Field(default_factory=ModerationConfig)
    automod: AutomodConfig = Field(default_factory=AutomodConfig)
    logs: LogsConfig = Field(default_factory=LogsConfig)
    welcome: WelcomeConfig = Field(default_factory=WelcomeConfig)
    verification: VerificationConfig = Field(default_factory=VerificationConfig)
    tickets: TicketsConfig = Field(default_factory=TicketsConfig)
    levels: LevelsConfig = Field(default_factory=LevelsConfig)
    economy: EconomyConfig = Field(default_factory=EconomyConfig)
    music: MusicConfig = Field(default_factory=MusicConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    stats: StatsChannelsConfig = Field(default_factory=StatsChannelsConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    nintendo: NintendoConfig = Field(default_factory=NintendoConfig)
    events: EventsConfig = Field(default_factory=EventsConfig)


# Polish labels for the web panel and `/konfiguracja pokaz`.
SECTION_LABELS: dict[str, str] = {
    "general": "Ogólne",
    "moderation": "Moderacja",
    "automod": "Automod",
    "logs": "Logi",
    "welcome": "Powitania",
    "verification": "Weryfikacja",
    "tickets": "Tickety",
    "levels": "Poziomy",
    "economy": "Ekonomia",
    "music": "Muzyka",
    "notifications": "Powiadomienia",
    "stats": "Kanały statystyk",
    "ai": "AI",
    "nintendo": "Nintendo",
    "events": "Eventy",
}
