"""Claude calls: structured JSON output, one repair attempt, token and cost accounting.

The only module that talks to the Anthropic API; tests pass a fake client.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel, ValidationError

# USD per 1M tokens: (input, output). Cache writes cost 1.25x input, cache reads 0.1x input.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}
DEFAULT_PRICE = (4.0, 20.0)

# Images are ~(width * height) / 750 tokens; frames are at most 768 px on the long side.
IMAGE_TOKENS_768 = 768 * 432 // 750
CHARS_PER_TOKEN = 3.0  # Polish text is token-dense

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cost_usd=round(self.cost_usd + other.cost_usd, 6),
        )


def price(model: str) -> tuple[float, float]:
    return PRICES.get(model, DEFAULT_PRICE)


def cost_usd(model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    pin, pout = price(model)
    total = inp * pin + out * pout + cache_read * pin * 0.1 + cache_write * pin * 1.25
    return round(total / 1_000_000, 6)


def usage_from_response(model: str, usage: Any) -> Usage:
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return Usage(
        input_tokens=inp,
        output_tokens=out,
        cache_read_tokens=cr,
        cache_write_tokens=cw,
        cost_usd=cost_usd(model, inp, out, cr, cw),
    )


def image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def build_content(text: str, frames: list[tuple[str, Path]], task: str) -> list[dict]:
    """User content: context text, then (label, image) pairs, then the task."""
    content: list[dict] = [{"type": "text", "text": text}]
    for label, path in frames:
        if path.exists():
            content.append({"type": "text", "text": label})
            content.append(image_block(path))
    content.append({"type": "text", "text": task})
    return content


def estimate_tokens(system: str, content: list[dict]) -> int:
    chars = len(system) + sum(len(b.get("text", "")) for b in content if b["type"] == "text")
    images = sum(1 for b in content if b["type"] == "image")
    return int(chars / CHARS_PER_TOKEN) + images * IMAGE_TOKENS_768


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    return cost_usd(model, input_tokens, output_tokens)


class LLMError(RuntimeError):
    pass


class LLMResult(BaseModel):
    parsed: Any = None  # instance of the requested schema, or None
    raw: str
    usage: Usage
    model: str
    warning: str | None = None


def make_client(api_key: str = "") -> Any:
    import anthropic

    # An empty key falls back to the SDK's own resolution (env, `ant auth login` profile).
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


class ClaudeCodeClient:
    """Runs `claude -p` (Claude Code signed in with a Claude subscription) instead of the API.

    No tools, our own system prompt, images passed as base64 content blocks over stream-json,
    output constrained by --json-schema. API keys are removed from the environment so the
    subscription is used, never pay-as-you-go API billing.
    """

    def __init__(self, binary: str = "claude", timeout_s: float = 900.0):
        self.binary = binary
        self.timeout_s = timeout_s

    def command(self, *, model: str, system: str, schema: type[BaseModel], effort: str) -> list[str]:
        return [
            self.binary, "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json", "--verbose",
            "--tools", "",
            "--system-prompt", system,
            "--json-schema", json.dumps(schema.model_json_schema(), ensure_ascii=False),
            "--model", model,
            "--effort", effort,
            "--no-session-persistence",
        ]  # fmt: skip

    def run(self, cmd: list[str], stdin: str) -> str:
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        # Outside the repository, so no CLAUDE.md or project settings leak into the prompt.
        with tempfile.TemporaryDirectory(prefix="vra-claude-") as cwd:
            try:
                proc = subprocess.run(
                    cmd, input=stdin, capture_output=True, text=True, cwd=cwd, env=env, timeout=self.timeout_s
                )
            except FileNotFoundError as e:
                raise LLMError(f"Nie znaleziono `{self.binary}` (Claude Code) w PATH.") from e
            except subprocess.TimeoutExpired as e:
                raise LLMError(f"`claude -p` nie odpowiedział w {self.timeout_s:.0f} s.") from e
        return proc.stdout

    def ask(
        self, *, model: str, system: str, content: list[dict], schema: type[BaseModel], effort: str
    ) -> Any:
        line = json.dumps(
            {"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False
        )
        out = self.run(self.command(model=model, system=system, schema=schema, effort=effort), line + "\n")
        return parse_claude_code_output(out, model)


def parse_claude_code_output(stdout: str, model: str) -> Any:
    """The `result` event of `claude -p --output-format stream-json` -> an API-like response."""
    result = None
    served = model
    for raw_line in stdout.splitlines():
        try:
            ev = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            served = (ev.get("message") or {}).get("model") or served
        if ev.get("type") == "result":
            result = ev
    if result is None:
        raise LLMError("`claude -p` nie zwrócił wyniku. " + stdout[-300:])
    text = result.get("result") or ""
    if result.get("is_error"):
        if "authenticate" in text.lower() or "login" in text.lower() or "401" in text:
            raise LLMError("Claude Code nie jest zalogowany. Uruchom w terminalu: claude auth login")
        if "limit" in text.lower():
            raise LLMError(f"Limit subskrypcji Claude: {text}")
        raise LLMError(f"`claude -p` zwrócił błąd: {text[:300]}")
    structured = result.get("structured_output")
    raw = json.dumps(structured, ensure_ascii=False) if structured is not None else text
    u = result.get("usage") or {}
    usage = SimpleNamespace(
        input_tokens=u.get("input_tokens", 0),
        output_tokens=u.get("output_tokens", 0),
        cache_read_input_tokens=u.get("cache_read_input_tokens", 0),
        cache_creation_input_tokens=u.get("cache_creation_input_tokens", 0),
    )
    return SimpleNamespace(
        parsed_output=None,  # validated by call_structured from `raw`
        content=[SimpleNamespace(type="text", text=raw)],
        usage=usage,
        stop_reason="end_turn",
        model=served,
        subscription=True,
    )


def _text(response: Any) -> str:
    return "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")


def _usage(model: str, response: Any) -> Usage:
    u = usage_from_response(model, response.usage)
    if getattr(response, "subscription", False):
        u.cost_usd = 0.0  # covered by the Claude subscription
    return u


def call_structured[T: BaseModel](
    client: Any,
    *,
    model: str,
    system: str,
    content: list[dict],
    schema: type[T],
    effort: str = "medium",
) -> LLMResult:
    """One structured call; on an invalid/missing result one repair attempt, then raw + warning."""
    import anthropic

    system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    messages: list[dict] = [{"role": "user", "content": content}]

    def ask(msgs: list[dict]) -> Any:
        if isinstance(client, ClaudeCodeClient):
            return client.ask(
                model=model, system=system, content=msgs[-1]["content"], schema=schema, effort=effort
            )
        try:
            return client.beta.messages.parse(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system_blocks,
                messages=msgs,
                output_format=schema,
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise LLMError("Nieprawidłowy klucz API Anthropic (ANTHROPIC_API_KEY w .env).") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Limit zapytań API Anthropic wyczerpany, spróbuj później.") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Brak połączenia z API Anthropic.") from e

    response = ask(messages)
    usage = _usage(model, response)
    raw = _text(response)

    def check(resp: Any, text: str) -> tuple[T | None, str | None]:
        if getattr(resp, "stop_reason", None) == "refusal":
            return None, "model odmówił odpowiedzi (refusal)"
        parsed = getattr(resp, "parsed_output", None)
        if parsed is not None:
            return parsed, None
        try:
            return schema.model_validate_json(text), None
        except ValidationError as e:
            return None, f"niepoprawny JSON: {e.error_count()} błędów walidacji"

    parsed, problem = check(response, raw)
    if parsed is None and problem and "refusal" not in problem:
        # A fresh request (no edited history): the same content plus a note about the failure.
        note = {
            "type": "text",
            "text": f"Poprzednia odpowiedź nie przeszła walidacji ({problem}). "
            "Zwróć odpowiedź poprawną względem schematu.",
        }
        repair = [{"role": "user", "content": [*content, note]}]
        response = ask(repair)
        usage = usage + _usage(model, response)
        raw = _text(response)
        parsed, problem = check(response, raw)

    served = getattr(response, "model", None) or model
    return LLMResult(parsed=parsed, raw=raw, usage=usage, model=served, warning=problem)
