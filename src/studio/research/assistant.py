"""Research assistant: Claude with web search finds facts for a video, each with a source.

All Claude API calls of the app live here, so tests can pass a fake client.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, ValidationError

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

REPAIR_PROMPT = (
    "Twoja poprzednia odpowiedź nie była poprawnym JSON-em w wymaganym formacie. "
    "Przepisz ją jako jeden poprawny obiekt JSON z kluczami facts i not_found, bez "
    "żadnego innego tekstu. Nie dodawaj nowych faktów.\n\nPoprzednia odpowiedź:\n"
)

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


@dataclass
class AssistantResult:
    answer: AssistantAnswer | None
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    error: str | None = None
    raw_text: str | None = None
    not_found: list[str] = field(default_factory=list)

    def cost_usd(self, settings: Settings) -> float:
        return (
            self.input_tokens * settings.price_input_per_mtok / 1_000_000
            + self.output_tokens * settings.price_output_per_mtok / 1_000_000
            + self.web_searches * settings.price_per_search
        )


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
    """Parse the JSON object from the model's final text (fenced or bare)."""
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced[-1] if fenced else text[text.find("{") : text.rfind("}") + 1]
    if not candidate:
        raise ValueError("no JSON object in the answer")
    return AssistantAnswer.model_validate(json.loads(candidate))


def _text_of(content: list[Any]) -> str:
    return "\n".join(block.text for block in content if getattr(block, "type", None) == "text")


def _add_usage(result: AssistantResult, response: Any) -> None:
    usage = response.usage
    result.input_tokens += usage.input_tokens or 0
    result.output_tokens += usage.output_tokens or 0
    server = getattr(usage, "server_tool_use", None)
    if server is not None:
        result.web_searches += getattr(server, "web_search_requests", 0) or 0


def _create(client: Any, settings: Settings, **kwargs: Any) -> Any:
    return client.beta.messages.create(
        model=settings.model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        **kwargs,
    )


def run_research(
    question: str,
    video: Video,
    settings: Settings,
    client: Any | None = None,
    today: date | None = None,
) -> AssistantResult:
    """Ask Claude (with web search) for sourced facts. Never raises on API errors."""
    result = AssistantResult(answer=None)
    try:
        client = client or anthropic.Anthropic()
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": f"{video_context(video, today or date.today())}\n\nCzego szukam: "
                f"{question}",
            }
        ]
        tools = [
            {
                "type": "web_search_20260318",
                "name": "web_search",
                "max_uses": settings.research_max_searches,
            }
        ]
        response = _create(client, settings, messages=messages, tools=tools)
        _add_usage(result, response)
        # Server tools may pause a long turn; continue it a few times at most.
        for _ in range(3):
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
            response = _create(client, settings, messages=messages, tools=tools)
            _add_usage(result, response)

        if response.stop_reason == "refusal":
            result.error = "Model odmówił odpowiedzi na to zapytanie."
            return result

        text = _text_of(response.content)
        try:
            result.answer = extract_json(text)
        except (ValueError, ValidationError):
            # One repair attempt without tools, then keep the raw text.
            repair = _create(
                client,
                settings,
                messages=[{"role": "user", "content": REPAIR_PROMPT + text}],
            )
            _add_usage(result, repair)
            try:
                result.answer = extract_json(_text_of(repair.content))
            except (ValueError, ValidationError) as exc:
                result.error = f"Nie udało się odczytać odpowiedzi asystenta ({exc})."
                result.raw_text = text
                return result
        result.not_found = result.answer.not_found
    except anthropic.AuthenticationError:
        result.error = (
            "Brak dostępu do Claude API. Zaloguj się poleceniem `ant auth login` "
            "albo ustaw ANTHROPIC_API_KEY w pliku .env."
        )
    except anthropic.RateLimitError:
        result.error = "Przekroczony limit zapytań do Claude API. Spróbuj za chwilę."
    except anthropic.APIStatusError as exc:
        result.error = f"Błąd Claude API ({exc.status_code}): {exc.message}"
    except anthropic.APIConnectionError:
        result.error = "Brak połączenia z Claude API. Sprawdź internet."
    except anthropic.AnthropicError as exc:
        # e.g. no credentials configured at all
        result.error = (
            "Claude API nie jest skonfigurowane. Zaloguj się poleceniem `ant auth login` "
            f"albo ustaw ANTHROPIC_API_KEY w pliku .env. ({exc})"
        )
    return result
