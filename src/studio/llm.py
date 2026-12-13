"""Shared Claude API call: JSON answer validated by pydantic, one repair attempt, cost log.

All Claude API calls of the app go through `ask_json`, so tests can pass a fake client.
"""

import json
import re
from dataclasses import dataclass
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from studio.config import Settings

REPAIR_PROMPT = (
    "Twoja poprzednia odpowiedź nie była poprawnym JSON-em w wymaganym formacie. "
    "Przepisz ją jako jeden poprawny obiekt JSON zgodny z formatem z instrukcji, bez "
    "żadnego innego tekstu. Nie dodawaj nowych treści.\n\nPoprzednia odpowiedź:\n"
)


@dataclass
class LLMResult[T: BaseModel]:
    answer: T | None
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    error: str | None = None
    raw_text: str | None = None

    def cost_usd(self, settings: Settings) -> float:
        return (
            self.input_tokens * settings.price_input_per_mtok / 1_000_000
            + self.output_tokens * settings.price_output_per_mtok / 1_000_000
            + self.web_searches * settings.price_per_search
        )


def extract_json[T: BaseModel](text: str, model: type[T]) -> T:
    """Parse the JSON object from the model's final text (fenced or bare)."""
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced[-1] if fenced else text[text.find("{") : text.rfind("}") + 1]
    if not candidate:
        raise ValueError("no JSON object in the answer")
    return model.model_validate(json.loads(candidate))


def _text_of(content: list[Any]) -> str:
    return "\n".join(block.text for block in content if getattr(block, "type", None) == "text")


def _add_usage(result: LLMResult, response: Any) -> None:
    usage = response.usage
    result.input_tokens += usage.input_tokens or 0
    result.output_tokens += usage.output_tokens or 0
    server = getattr(usage, "server_tool_use", None)
    if server is not None:
        result.web_searches += getattr(server, "web_search_requests", 0) or 0


def _create(client: Any, settings: Settings, system: str, **kwargs: Any) -> Any:
    return client.beta.messages.create(
        model=settings.model,
        max_tokens=16000,
        system=system,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        **kwargs,
    )


def ask_json[T: BaseModel](
    system: str,
    user: str,
    model: type[T],
    settings: Settings,
    client: Any | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> LLMResult[T]:
    """Ask Claude for a JSON answer matching `model`. Never raises on API errors."""
    result: LLMResult[T] = LLMResult(answer=None)
    extra: dict[str, Any] = {"tools": tools} if tools else {}
    try:
        client = client or anthropic.Anthropic()
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        response = _create(client, settings, system, messages=messages, **extra)
        _add_usage(result, response)
        # Server tools may pause a long turn; continue it a few times at most.
        for _ in range(3):
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
            response = _create(client, settings, system, messages=messages, **extra)
            _add_usage(result, response)

        if response.stop_reason == "refusal":
            result.error = "Model odmówił odpowiedzi na to zapytanie."
            return result

        text = _text_of(response.content)
        try:
            result.answer = extract_json(text, model)
        except (ValueError, ValidationError):
            # One repair attempt without tools, then keep the raw text.
            repair = _create(
                client,
                settings,
                system,
                messages=[{"role": "user", "content": REPAIR_PROMPT + text}],
            )
            _add_usage(result, repair)
            try:
                result.answer = extract_json(_text_of(repair.content), model)
            except (ValueError, ValidationError) as exc:
                result.error = f"Nie udało się odczytać odpowiedzi asystenta ({exc})."
                result.raw_text = text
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
