import json
import subprocess

from pydantic import BaseModel

from studio import llm
from studio.config import Settings


class Answer(BaseModel):
    facts: list[str] = []


def fake_runner(payload, returncode=0, calls=None):
    def run(args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        stdout = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr="")

    return run


OK = {
    "type": "result",
    "is_error": False,
    "result": "",
    "structured_output": {"facts": ["a"]},
    "total_cost_usd": 0.05,
    "usage": {
        "input_tokens": 10,
        "cache_read_input_tokens": 90,
        "output_tokens": 20,
        "server_tool_use": {"web_search_requests": 2},
    },
}


def test_claude_code_uses_subscription_and_structured_output(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    calls = []
    settings = Settings(model="claude-sonnet-5-5")
    result = llm.ask_json(
        "system", "pytanie", Answer, settings, web_searches=3, runner=fake_runner(OK, calls=calls)
    )
    assert result.answer.facts == ["a"]
    assert result.backend == "claude_code"
    assert result.cost_usd(settings) == 0.0
    assert result.model_label(settings) == "claude-code:claude-sonnet-5-5"
    assert (result.input_tokens, result.output_tokens, result.web_searches) == (100, 20, 2)

    args, kwargs = calls[0]
    assert args[:2] == ["claude", "-p"]
    assert args[args.index("--system-prompt") + 1] == "system"
    assert args[args.index("--tools") + 1] == "WebSearch,WebFetch"
    assert json.loads(args[args.index("--json-schema") + 1])["type"] == "object"
    assert kwargs["input"] == "pytanie"
    assert "ANTHROPIC_API_KEY" not in kwargs["env"]


def test_claude_code_without_web_search_has_no_tools():
    args = llm.claude_code_args("s", Answer, Settings(), web_searches=0)
    assert args[args.index("--tools") + 1] == ""
    assert "--allowedTools" not in args


def test_claude_code_falls_back_to_text_json():
    payload = dict(OK, structured_output=None, result='Wynik: {"facts": ["b"]}')
    result = llm.ask_json("s", "u", Answer, Settings(), runner=fake_runner(payload))
    assert result.answer.facts == ["b"]


def test_claude_code_not_signed_in():
    payload = {"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}
    result = llm.ask_json("s", "u", Answer, Settings(), runner=fake_runner(payload, 1))
    assert result.error == llm.NOT_SIGNED_IN
    assert result.answer is None


def test_claude_code_garbage_output_and_missing_binary(monkeypatch):
    result = llm.ask_json("s", "u", Answer, Settings(), runner=fake_runner("crash", 2))
    assert "kod 2" in result.error

    def missing(*args, **kwargs):
        raise FileNotFoundError

    result = llm.ask_json("s", "u", Answer, Settings(), runner=missing)
    assert "STUDIO_LLM_BACKEND=api" in result.error


def test_resolve_backend(monkeypatch):
    monkeypatch.setattr(llm.shutil, "which", lambda name: None)
    assert llm.resolve_backend(Settings()) == "api"
    monkeypatch.setattr(llm.shutil, "which", lambda name: "/usr/local/bin/claude")
    assert llm.resolve_backend(Settings()) == "claude_code"
    assert llm.resolve_backend(Settings(llm_backend="api")) == "api"


def test_api_key_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-test\nSTUDIO_LLM_BACKEND=api\n")
    settings = Settings(_env_file=env)
    assert settings.anthropic_api_key.get_secret_value() == "sk-test"
    assert settings.llm_backend == "api"
