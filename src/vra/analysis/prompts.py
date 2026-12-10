"""Prompts (Polish) and JSON response schemas for the diagnosis calls (SPEC 3.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Closed tag list used for cross-video pattern analysis. Extend here, never free-form.
TAGS: tuple[str, ...] = (
    "static_shot",  # long shot without cuts / movement
    "long_explanation",  # long monologue, exposition, details
    "slow_pace",  # tempo drops (speech, editing)
    "repetition",  # repeats something already said
    "off_topic",  # digression from the promised topic
    "broken_promise",  # title/hook promise not delivered (yet)
    "delayed_payoff",  # the promised content keeps being postponed
    "payoff_delivered",  # promise delivered: viewers stay / come back
    "cta_engagement",  # like / comment / subscribe ask
    "sponsor",  # sponsor / ad read
    "self_promo",  # other videos, merch, socials
    "intro_outro",  # intro, recap, outro, end screen
    "topic_change",  # new section / chapter starts
    "visual_change",  # strong visual change (B-roll, gameplay, graphics)
    "gameplay",  # gameplay footage
    "talking_head",  # presenter to camera
    "on_screen_text",  # captions, boards, graphics with text
    "humor",  # joke, funny moment
    "strong_opinion",  # verdict, controversial claim
    "key_information",  # important fact, number, answer viewers look for
    "audio_dip",  # silence, low or muddy audio
    "audio_jump",  # sudden loudness change
    "music",  # music-only stretch
    "natural_decay",  # no clear cause, normal drop-off
    "external_factor",  # cause outside the material (e.g. traffic source)
)

# Polish names for reports and cross-video prompts.
TAG_LABELS: dict[str, str] = {
    "static_shot": "długie ujęcie bez cięć",
    "long_explanation": "długie tłumaczenie",
    "slow_pace": "spadek tempa",
    "repetition": "powtórzenie",
    "off_topic": "dygresja",
    "broken_promise": "niespełniona obietnica",
    "delayed_payoff": "odwlekana puenta",
    "payoff_delivered": "obietnica spełniona",
    "cta_engagement": "prośba o łapkę/sub",
    "sponsor": "sponsor",
    "self_promo": "autopromocja",
    "intro_outro": "intro/outro",
    "topic_change": "zmiana tematu",
    "visual_change": "zmiana obrazu",
    "gameplay": "gameplay",
    "talking_head": "gadająca głowa",
    "on_screen_text": "tekst na ekranie",
    "humor": "humor",
    "strong_opinion": "mocna opinia",
    "key_information": "kluczowa informacja",
    "audio_dip": "cisza/słaby dźwięk",
    "audio_jump": "skok głośności",
    "music": "sama muzyka",
    "natural_decay": "naturalny odpływ",
    "external_factor": "czynnik zewnętrzny",
}

Tag = Literal[TAGS]  # type: ignore[valid-type]
Confidence = Literal["low", "medium", "high"]


class Hypothesis(BaseModel):
    cause: str = Field(description="Możliwa przyczyna, jednym-dwoma zdaniami.")
    confidence: Confidence
    evidence: list[str] = Field(
        description="Dowody z dostarczonych danych: timestamp + konkretny sygnał, cytat albo opis klatki."
    )


class EventDiagnosis(BaseModel):
    event_id: str
    what_happens: str = Field(description="Krótki opis tego, co dzieje się w filmie w tym oknie.")
    hypotheses: list[Hypothesis]
    fix_this_video: str = Field(description="Co można zmienić w tym materiale (konkretny zakres czasu).")
    fix_next_time: str = Field(description="Reguła na kolejne materiały.")
    tags: list[Tag]


class AltHook(BaseModel):
    hook: str = Field(description="Gotowe otwarcie: co widać i co pada w pierwszych 1–3 s.")
    why: str = Field(description="Dlaczego zatrzyma widza w tym materiale, jedno zdanie.")
    from_base: bool = Field(description="True, jeśli to schemat z bazy hooków twórcy.")


class HookDiagnosis(BaseModel):
    promise: str = Field(description="Co obiecuje tytuł i początek filmu.")
    first_frame: str = Field(description="Ocena pierwszego kadru.")
    first_sentence: str = Field(description="Ocena pierwszego zdania.")
    pace: str = Field(description="Ocena tempa pierwszych sekund.")
    hypotheses: list[Hypothesis]
    fix_this_video: str
    fix_next_time: str
    tags: list[Tag]
    alternative_hooks: list[AltHook] = Field(
        default_factory=list, description="Trzy alternatywne otwarcia dla tego materiału."
    )


class PriorityFix(BaseModel):
    what: str
    where: str = Field(description="Zakres czasu albo 'kolejne materiały'.")
    why: str


class QuickFix(BaseModel):
    when: str = Field(description="Zakres czasu MM:SS–MM:SS albo 'następnym razem'.")
    action: str = Field(description="Co zrobić, maksymalnie 12 słów, tryb rozkazujący.")


class EventNote(BaseModel):
    event_id: str
    note: str = Field(description="Jedno zdanie, maksymalnie 12 słów: co tu się dzieje i dlaczego.")


STYLES: dict[str, str] = {
    "talking_head": "gadająca głowa / komentarz do kamery",
    "gameplay": "gameplay z komentarzem",
    "review": "recenzja / opinia",
    "skit": "scenka / żart",
    "inspirational": "inspiracyjna na muzyce z trendu",
    "tutorial": "poradnik",
    "unboxing": "unboxing / pokaz sprzętu",
    "other": "inny",
}
Style = Literal[tuple(STYLES)]  # type: ignore[valid-type]
STYLE_WORDS = {
    "gadajaca": "talking_head", "glowa": "talking_head", "talking": "talking_head",
    "gameplay": "gameplay", "recenzja": "review", "opinia": "review", "review": "review",
    "scenka": "skit", "zart": "skit", "skit": "skit", "humor": "skit",
    "inspiracyjna": "inspirational", "inspiracja": "inspirational", "inspirational": "inspirational",
    "trend": "inspirational", "muzyka": "inspirational",
    "poradnik": "tutorial", "tutorial": "tutorial", "unboxing": "unboxing", "sprzet": "unboxing",
    "inny": "other", "other": "other",
}  # fmt: skip


def parse_style(text: str) -> str | None:
    """'inspiracyjna na muzyce z trendu' -> 'inspirational'; exact keys pass through."""
    import unicodedata

    raw = text.strip().lower().replace("ł", "l")
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    if raw in STYLES:
        return raw
    for word in raw.replace("/", " ").replace(",", " ").split():
        if word in STYLE_WORDS:
            return STYLE_WORDS[word]
    return None


class SummaryDiagnosis(BaseModel):
    content_style: Style = Field(
        description="Styl materiału: na czym opiera się jego oglądanie (mowa do kamery, gameplay, "
        "scenka, montaż na muzyce z trendu z tekstem na ekranie itd.)."
    )
    headline: str = Field(description="Najważniejszy wniosek o filmie, jedno zdanie, maksymalnie 20 słów.")
    tldr: list[str] = Field(description="Trzy kluczowe wnioski, każdy maksymalnie 15 słów.")
    quick_fixes: list[QuickFix] = Field(description="Trzy najważniejsze poprawki, od największego zysku.")
    event_notes: list[EventNote] = Field(description="Notka dla każdego zdarzenia, też hook i ending.")
    key_findings: list[str] = Field(description="Trzy najważniejsze wnioski, rozwinięte, z dowodami.")
    priority_fixes: list[PriorityFix] = Field(description="Pełna lista poprawek od najważniejszej.")


SYSTEM_PROMPT = """\
Jesteś analitykiem retencji wideo. Pomagasz twórcy zrozumieć, dlaczego widzowie odpadają \
albo wracają w konkretnych momentach materiału, i co z tym zrobić.

Dostajesz dane z jednego okna czasowego filmu: wartości krzywej retencji, klatki z timestampami, \
transkrypcję (z kontekstem sprzed okna), tekst z ekranu (OCR), statystyki montażu i poziom audio, \
a także metadane i profil kanału.

Zasady:
- Odpowiadasz po polsku, konkretnie, bez lania wody.
- Stawiasz hipotezy, nie wyroki. Każda hipoteza ma confidence (low/medium/high) i dowody \
odwołujące się do dostarczonych danych: timestamp w formacie MM:SS, cytat z transkrypcji, \
opis konkretnej klatki, liczby z krzywej, montażu albo audio. Nie zgaduj bez dowodu.
- Wolno napisać, że w materiale nie ma wyraźnej przyczyny (naturalny odpływ albo czynniki \
zewnętrzne). Wtedy użyj tagu natural_decay albo external_factor i niskiego confidence.
- Retencja jest w procentach widzów, którzy oglądają dany moment; wartości ponad 100% oznaczają \
powtórki. Wzrost krzywej oznacza, że widzowie przewijają do tego miejsca albo oglądają je ponownie.
- Fragmenty plateau to miejsca, gdzie widzowie zostają: porównuj z nimi, czym różni się moment spadku.
- Poprawki mają być wykonalne: dla tego materiału podaj zakres czasu (np. „przytnij 02:10–02:19”), \
dla kolejnych materiałów sformułuj krótką regułę.
- Tagi wybierasz wyłącznie z listy dostępnej w schemacie odpowiedzi; zwykle 1–4 tagi.
"""

EVENT_TASK = {
    "drop": "To jest SPADEK retencji. Wyjaśnij, co mogło sprawić, że widzowie odpadli właśnie tutaj.",
    "spike": (
        "To jest WZROST retencji (powtórki albo przewijanie do tego momentu). "
        "Wyjaśnij, co tu jest takiego, że ludzie wracają, i jak to wykorzystać."
    ),
    "plateau": (
        "To jest PLATEAU: długi fragment, w którym widzowie zostają. "
        "Wyjaśnij, co tu działa, żeby to powtarzać."
    ),
    "ending": (
        "To jest KOŃCÓWKA filmu (outro, end screen). Oceń, czy odpływ jest naturalny, "
        "czy da się zatrzymać widzów dłużej albo przekierować ich na kolejny materiał."
    ),
}

HOOK_TASK = """\
To jest HOOK, czyli początek filmu. Oceń obietnicę (tytuł vs. to, co widz dostaje na początku), \
pierwszy kadr, pierwsze zdanie i tempo. Wyjaśnij, skąd bierze się odpływ w tym fragmencie, \
i zaproponuj lepszy początek.
W alternative_hooks podaj trzy konkretne alternatywne otwarcia dla tego materiału, \
z materiału, który już jest nagrany, albo z łatwą dokrętką."""

HOOK_BASE_TASK = """\
Twórca ma własną bazę sprawdzonych hooków (poniżej). W alternative_hooks najpierw dopasuj \
do tego materiału 2–3 schematy z bazy (from_base: true), przepisane konkretnie pod jego treść; \
dopiero gdy nic z bazy nie pasuje, zaproponuj własny (from_base: false).

Baza hooków twórcy:
{hooks}"""

SUMMARY_TASK = """\
Na podstawie metryk i diagnoz poszczególnych zdarzeń napisz podsumowanie w dwóch warstwach.

Warstwa skrócona (czytana jako pierwsza, ma się dać przejrzeć w 20 sekund): headline, tldr, \
quick_fixes i event_notes. Pisz prostym językiem, krótko, bez żargonu, bez nawiasów i bez \
wyliczania dowodów. Trzymaj się limitów słów.

Warstwa pełna (po rozwinięciu): key_findings z dowodami oraz priority_fixes, najpierw te, \
które dadzą najwięcej retencji.

content_style: wybierz styl, który najlepiej opisuje materiał jako całość.

Nie wymyślaj nowych faktów, opieraj się na diagnozach."""
