"""Domain model: a video goes through stages; its content type decides which fields matter."""

from datetime import UTC, date, datetime
from enum import StrEnum

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class ContentType(StrEnum):
    GAME_REVIEW = "game_review"
    ACCESSORY = "accessory"
    OPINION = "opinion"

    @property
    def label(self) -> str:
        return CONTENT_TYPE_LABELS[self]


CONTENT_TYPE_LABELS = {
    ContentType.GAME_REVIEW: "Recenzja gry",
    ContentType.ACCESSORY: "Akcesorium / sprzęt",
    ContentType.OPINION: "Felieton",
}


class Stage(StrEnum):
    IDEA = "idea"
    RESEARCH = "research"
    SCRIPT = "script"
    RECORDING = "recording"
    EDITING = "editing"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"

    @property
    def label(self) -> str:
        return STAGE_LABELS[self]


STAGE_LABELS = {
    Stage.IDEA: "Pomysł",
    Stage.RESEARCH: "Research",
    Stage.SCRIPT: "Scenariusz",
    Stage.RECORDING: "Nagrywanie",
    Stage.EDITING: "Montaż",
    Stage.SCHEDULED: "Zaplanowany",
    Stage.PUBLISHED: "Opublikowany",
}


class Priority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def label(self) -> str:
        return {"low": "Niski", "medium": "Średni", "high": "Wysoki"}[self.value]

    @property
    def rank(self) -> int:
        return {"high": 0, "medium": 1, "low": 2}[self.value]


# Type-specific fields shown in forms, per content type.
TYPE_FIELDS: dict[ContentType, list[tuple[str, str]]] = {
    ContentType.GAME_REVIEW: [
        ("game_title", "Gra"),
        ("platform", "Platforma"),
        ("release_date", "Data premiery"),
    ],
    ContentType.ACCESSORY: [
        ("manufacturer", "Producent"),
        ("product_model", "Model"),
        ("platform", "Platforma / kompatybilność"),
    ],
    ContentType.OPINION: [
        ("topic", "Temat"),
    ],
}


class Video(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str
    content_type: ContentType = Field(default=ContentType.GAME_REVIEW, index=True)
    stage: Stage = Field(default=Stage.IDEA, index=True)
    priority: Priority = Field(default=Priority.MEDIUM)
    planned_publish_date: date | None = Field(default=None, index=True)
    published_date: date | None = None
    youtube_video_id: str | None = None
    notes: str = ""

    # Game review
    game_title: str | None = None
    release_date: date | None = None
    # Game review / accessory
    platform: str | None = None
    # Accessory
    manufacturer: str | None = None
    product_model: str | None = None
    # Opinion piece
    topic: str | None = None

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def subject(self) -> str:
        """Short line describing what the video is about, based on its type."""
        if self.content_type == ContentType.GAME_REVIEW:
            parts = [self.game_title, self.platform]
        elif self.content_type == ContentType.ACCESSORY:
            parts = [self.manufacturer, self.product_model]
        else:
            parts = [self.topic]
        return " · ".join(p for p in parts if p)


class Tone(StrEnum):
    PLUS = "plus"
    MINUS = "minus"
    NEUTRAL = "neutral"

    @property
    def label(self) -> str:
        return {"plus": "Zaleta", "minus": "Problem", "neutral": "Obserwacja"}[self.value]


class ScriptSection(SQLModel, table=True):
    """One section of a video's script outline, created from a template."""

    id: int | None = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="video.id", index=True)
    template_key: str  # which ScriptTemplate the section came from
    key: str  # e.g. "01"; looks up title/hints in the template
    position: int
    body: str = ""
    updated_at: datetime = Field(default_factory=utcnow)


class Argument(SQLModel, table=True):
    """Argument card: observation -> example -> conclusion -> where it is shown on screen."""

    id: int | None = Field(default=None, primary_key=True)
    section_id: int = Field(foreign_key="scriptsection.id", index=True)
    position: int
    tone: Tone = Field(default=Tone.NEUTRAL)
    observation: str = ""
    example: str = ""
    conclusion: str = ""
    footage: str = ""
    footage_done: bool = False

    @property
    def is_complete(self) -> bool:
        return all(
            f.strip() for f in (self.observation, self.example, self.conclusion, self.footage)
        )


class ResearchKind(StrEnum):
    FACT = "fact"
    NOTE = "note"
    LINK = "link"
    MEASUREMENT = "measurement"
    QUOTE = "quote"

    @property
    def label(self) -> str:
        return {
            "fact": "Fakt",
            "note": "Notatka",
            "link": "Link",
            "measurement": "Pomiar",
            "quote": "Cytat",
        }[self.value]


class ResearchStatus(StrEnum):
    TO_CHECK = "to_check"
    VERIFIED = "verified"
    OWN = "own"  # author's own observation or measurement, not an external fact

    @property
    def label(self) -> str:
        return {
            "to_check": "Do sprawdzenia",
            "verified": "Zweryfikowane",
            "own": "Własne",
        }[self.value]


class ResearchItem(SQLModel, table=True):
    """A piece of research attached to a video, optionally pinned to one argument card."""

    id: int | None = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="video.id", index=True)
    kind: ResearchKind = Field(default=ResearchKind.NOTE)
    status: ResearchStatus = Field(default=ResearchStatus.TO_CHECK)
    title: str
    content: str = ""
    source_url: str | None = None
    source_name: str | None = None
    checked_on: date | None = None  # when the source was checked (prices, versions change)
    argument_id: int | None = Field(default=None, foreign_key="argument.id", index=True)
    from_assistant: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class ResearchRun(SQLModel, table=True):
    """One call of the research assistant, kept for cost tracking and debugging."""

    id: int | None = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="video.id", index=True)
    question: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    cost_usd: float = 0.0
    items_added: int = 0
    error: str | None = None
    raw_response: str | None = None  # kept only when the answer could not be parsed
    created_at: datetime = Field(default_factory=utcnow)


class AssistantMode(StrEnum):
    OUTLINE = "outline"  # notes -> section bodies and argument cards
    HOOKS = "hooks"  # thesis and hook proposals
    QA = "qa"  # quality check of the outline (skill section 9)
    THUMBNAIL = "thumbnail"  # thumbnail layout ideas based on the script
    TITLES = "titles"  # three different titles for a YouTube A/B test

    @property
    def label(self) -> str:
        return {
            "outline": "Konspekt z notatek",
            "hooks": "Teza i hooki",
            "qa": "Kontrola jakości",
            "thumbnail": "Pomysły na miniaturę",
            "titles": "Tytuły do testu A/B",
        }[self.value]


class AssistantRun(SQLModel, table=True):
    """One call of the script assistant. The proposal waits here until Kuba accepts it."""

    id: int | None = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="video.id", index=True)
    mode: AssistantMode
    notes: str = ""  # author's input (notes from playing, wishes)
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    result_json: str | None = None  # validated proposal
    applied_at: datetime | None = None
    error: str | None = None
    raw_response: str | None = None  # kept only when the answer could not be parsed
    created_at: datetime = Field(default_factory=utcnow)
