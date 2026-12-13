"""Shared Claude call: JSON answer validated by pydantic, one repair attempt, cost log.

Two backends:
- claude_code: runs the `claude` CLI (Claude Code) in print mode, signed in with Kuba's own
  Claude subscription, so calls use the plan's limits instead of API credits;
- api: the Claude API through the anthropic SDK, billed per token.

All Claude calls of the app go through `ask_json`, so tests can pass a fake client or runner.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, ValidationError

from studio.config import Settings

REPAIR_PROMPT = (
    "Twoja poprzednia odpowiedź nie była poprawnym JSON-em w wymaganym formacie. "
    "Przepisz ją jako jeden poprawny obiekt JSON zgodny z formatem z instrukcji, bez "
    "żadnego innego tekstu. Nie dodawaj nowych treści.\n\nPoprzednia odpowiedź:\n"
)


SUBSCRIPTION_PREFIX = "claude-code:"  # model label of runs paid by the subscription

Backend = Literal["claude_code", "api"]
Runner = Callable[..., subprocess.CompletedProcess]


@dataclass
class LLMResult[T: BaseModel]:
    answer: T | None
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    error: str | None = None
    raw_text: str | None = None
    backend: Backend = "api"

    def model_label(self, settings: Settings) -> str:
        prefix = SUBSCRIPTION_PREFIX if self.backend == "claude_code" else ""
        return prefix + settings.model

    def cost_usd(self, settings: Settings) -> float:
        """API cost estimate; runs on the subscription cost nothing extra."""
        if self.backend == "claude_code":
            return 0.0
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


def resolve_backend(settings: Settings) -> Backend:
    if settings.llm_backend == "auto":
        return "claude_code" if shutil.which(settings.claude_bin) else "api"
    return settings.llm_backend


def ask_json[T: BaseModel](
    system: str,
    user: str,
    model: type[T],
    settings: Settings,
    client: Any | None = None,
    web_searches: int = 0,
    runner: Runner | None = None,
) -> LLMResult[T]:
    """Ask Claude for a JSON answer matching `model`. Never raises on API or CLI errors.

    `web_searches` > 0 lets Claude search the web (at most that many times on the API).
    Passing `client` forces the API backend, passing `runner` forces Claude Code.
    """
    backend = "api" if client else "claude_code" if runner else resolve_backend(settings)
    if backend == "claude_code":
        return _ask_claude_code(system, user, model, settings, web_searches, runner)
    return _ask_api(system, user, model, settings, client, web_searches)


# --- Claude Code (subscription) ------------------------------------------------

NOT_SIGNED_IN = (
    "Claude Code nie jest zalogowany. Otwórz Terminal, wpisz `claude`, wybierz logowanie "
    "kontem Claude (abonament) i spróbuj ponownie."
)


def claude_code_args(
    system: str, model: type[BaseModel], settings: Settings, web_searches: int
) -> list[str]:
    tools = "WebSearch,WebFetch" if web_searches else ""
    args = [
        settings.claude_bin,
        "-p",
        "--output-format",
        "json",
        "--model",
        settings.model,
        "--effort",
        "medium",
        "--system-prompt",
        system,
        "--json-schema",
        json.dumps(model.model_json_schema(), ensure_ascii=False),
        "--tools",
        tools,
        "--disallowedTools",
        "mcp__*",
        "--strict-mcp-config",
        "--setting-sources",
        "user",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--max-turns",
        str(2 + 2 * web_searches),
    ]
    if tools:
        args += ["--allowedTools", tools]
    return args


def _cli_env() -> dict[str, str]:
    """Environment for `claude`: drop API credentials so it signs in with the subscription."""
    env = dict(os.environ)
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(name, None)
    return env


def _ask_claude_code[T: BaseModel](
    system: str,
    user: str,
    model: type[T],
    settings: Settings,
    web_searches: int,
    runner: Runner | None,
) -> LLMResult[T]:
    result: LLMResult[T] = LLMResult(answer=None, backend="claude_code")
    run = runner or subprocess.run
    try:
        # An empty working directory keeps any project's CLAUDE.md, hooks and MCP out.
        with tempfile.TemporaryDirectory(prefix="studio-claude-") as cwd:
            proc = run(
                claude_code_args(system, model, settings, web_searches),
                input=user,
                capture_output=True,
                text=True,
                timeout=settings.claude_timeout_s,
                env=_cli_env(),
                cwd=cwd,
            )
    except FileNotFoundError:
        result.error = (
            f"Nie znalazłem polecenia `{settings.claude_bin}`. Zainstaluj Claude Code "
            "albo ustaw STUDIO_LLM_BACKEND=api w pliku .env."
        )
        return result
    except subprocess.TimeoutExpired:
        result.error = "Claude Code nie odpowiedział w wyznaczonym czasie. Spróbuj ponownie."
        return result

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        result.error = f"Claude Code zakończył się błędem (kod {proc.returncode}). {detail}"
        return result

    usage = payload.get("usage") or {}
    result.input_tokens = (
        (usage.get("input_tokens") or 0)
        + (usage.get("cache_creation_input_tokens") or 0)
        + (usage.get("cache_read_input_tokens") or 0)
    )
    result.output_tokens = usage.get("output_tokens") or 0
    result.web_searches = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0

    text = str(payload.get("result") or "")
    if payload.get("is_error") or proc.returncode != 0:
        lowered = text.lower()
        if any(w in lowered for w in ("sign", "log in", "logged in", "login", "authenticat")):
            result.error = NOT_SIGNED_IN
        elif "limit" in lowered:
            result.error = f"Wyczerpany limit abonamentu: {text}"
        else:
            result.error = f"Błąd Claude Code: {text or proc.stderr.strip()[:300]}"
        return result

    structured = payload.get("structured_output")
    try:
        if structured is not None:
            result.answer = model.model_validate(structured)
        else:
            result.answer = extract_json(text, model)
    except (ValueError, ValidationError) as exc:
        result.error = f"Nie udało się odczytać odpowiedzi asystenta ({exc})."
        result.raw_text = text or json.dumps(structured, ensure_ascii=False)
    return result


# --- Claude API ------------------------------------------------------------------


def _api_client(settings: Settings) -> Any:
    key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else ""
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def _ask_api[T: BaseModel](
    system: str,
    user: str,
    model: type[T],
    settings: Settings,
    client: Any | None,
    web_searches: int,
) -> LLMResult[T]:
    result: LLMResult[T] = LLMResult(answer=None)
    tools = (
        [{"type": "web_search_20260318", "name": "web_search", "max_uses": web_searches}]
        if web_searches
        else None
    )
    extra: dict[str, Any] = {"tools": tools} if tools else {}
    try:
        client = client or _api_client(settings)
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
