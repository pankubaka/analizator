"""Research assistant: Claude with web search finds facts for a video, each with a source."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from studio import llm
from studio.config import Settings
from studio.models import ContentType, Video

SYSTEM_PROMPT = """\
Jesteś asystentem researchu twórcy YouTube, który prowadzi polski kanał o Nintendo: \
recenzje gier, testy akcesoriów i felietony. Szukasz w sieci aktualnych faktów do \
konkretnego materiału.

Zasady:
- Podawaj tylko informacje, które znalazłeś w wynikach wyszukiwania w tej rozmowie. \
Każdy fakt musi mieć adres URL źródła, z którego pochodzi.
- Nie zgaduj liczb, cen, dat, wersji ani wyników testów. Jeśli czegoś nie znalazłeś, \
wpisz to do "not_found".
- Gdy źródła się różnią, napisz to wprost w treści faktu.
- Ceny podawaj z walutą, sklepem i rynkiem (najlepiej Polska). Wersje gier z numerem \
łatki i datą, jeśli są dostępne.
- Preferuj źródła oficjalne (Nintendo, wydawca, producent) i rzetelne serwisy.
- Nie oceniaj gry ani sprzętu za autora. Dostarczasz fakty, opinie zostawiasz jemu.
- Pisz po polsku, zwięźle: tytuł do 8 słów, treść 1–3 zdania.

Na końcu odpowiedz wyłącznie jednym blokiem JSON (bez komentarza przed ani po) w formacie:
{"facts": [{"kind": "fact" | "quote" | "link", "title": "...", "content": "...", \
"source_url": "https://...", "source_name": "..."}], "not_found": ["..."]}
"""

SUGGESTIONS: dict[ContentType, list[str]] = {
    ContentType.GAME_REVIEW: [
        "Cena w polskim eShopie i u największych sklepów",
        "Data premiery, wydawca i studio",
        "Aktualna wersja gry i najważniejsze łatki",
        "Co twórcy obiecywali przed premierą",
        "Tryby graficzne i deklarowane FPS na Switch 2",
    ],
    ContentType.ACCESSORY: [
        "Cena w PLN i gdzie kupić w Polsce",
        "Specyfikacja i kompatybilność (Switch 2 / Switch)",
        "Alternatywy w podobnej cenie",
        "Znane problemy zgłaszane przez użytkowników",
    ],
    ContentType.OPINION: [
        "Najnowsze oficjalne informacje w temacie",
        "Dane sprzedażowe i liczby z oficjalnych źródeł",
        "Wypowiedzi przedstawicieli Nintendo na ten temat",
    ],
}


class FoundFact(BaseModel):
    kind: Literal["fact", "quote", "link"] = "fact"
    title: str
    content: str = ""
    source_url: str
    source_name: str | None = None


class AssistantAnswer(BaseModel):
    facts: list[FoundFact] = []
    not_found: list[str] = []


AssistantResult = llm.LLMResult


def video_context(video: Video, today: date) -> str:
    lines = [
        f"Dzisiejsza data: {today.isoformat()}",
        f"Materiał: {video.title}",
        f"Typ: {video.content_type.label}",
    ]
    for name, label in [
        ("game_title", "Gra"),
        ("platform", "Platforma"),
        ("manufacturer", "Producent"),
        ("product_model", "Model"),
        ("topic", "Temat"),
    ]:
        value = getattr(video, name)
        if value:
            lines.append(f"{label}: {value}")
    return "\n".join(lines)


def extract_json(text: str) -> AssistantAnswer:
    return llm.extract_json(text, AssistantAnswer)


def run_research(
    question: str,
    video: Video,
    settings: Settings,
    client: Any | None = None,
    today: date | None = None,
) -> llm.LLMResult[AssistantAnswer]:
    """Ask Claude (with web search) for sourced facts. Never raises on API errors."""
    user = f"{video_context(video, today or date.today())}\n\nCzego szukam: {question}"
    tools = [
        {
            "type": "web_search_20260318",
            "name": "web_search",
            "max_uses": settings.research_max_searches,
        }
    ]
    return llm.ask_json(SYSTEM_PROMPT, user, AssistantAnswer, settings, client, tools=tools)
