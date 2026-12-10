"""Stage 2 without network: fake Claude client, diagnosis cache, report, SQLite."""

import json
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest
from typer.testing import CliRunner

from vra.analysis import llm
from vra.analysis.context import Artefacts, VideoMeta, build_context, render_context_text
from vra.analysis.diagnose import load_diagnoses, plan, run_diagnosis
from vra.analysis.prompts import (
    EventDiagnosis,
    EventNote,
    HookDiagnosis,
    Hypothesis,
    PriorityFix,
    QuickFix,
    SummaryDiagnosis,
)
from vra.config import PROFILES, Format, Platform, Settings
from vra.pipeline import run_offline
from vra.report.render import render_report
from vra.storage import db

from conftest import base_decay, sigmoid_step


def _instance(schema):
    hyp = [Hypothesis(cause="Długie ujęcie", confidence="medium", evidence=["00:31 — 12 s bez cięcia"])]
    if schema is EventDiagnosis:
        return EventDiagnosis(
            event_id="model-made-up",
            what_happens="Prośba o łapkę",
            hypotheses=hyp,
            fix_this_video="Przytnij 00:30–00:40",
            fix_next_time="CTA po pierwszej wartości",
            tags=["cta_engagement", "static_shot"],
        )
    if schema is HookDiagnosis:
        return HookDiagnosis(
            promise="Recenzja",
            first_frame="Twarz",
            first_sentence="Pytanie",
            pace="Wolne",
            hypotheses=hyp,
            fix_this_video="Krócej",
            fix_next_time="Od razu werdykt",
            tags=["slow_pace"],
        )
    return SummaryDiagnosis(
        content_style="talking_head",
        headline="Za długi wstęp",
        tldr=["Wstęp za długi", "Gameplay działa", "Za długie ujęcia"],
        quick_fixes=[QuickFix(when="00:00–00:30", action="Zacznij od gameplayu")],
        event_notes=[EventNote(event_id="drop_01", note="Prośba o łapkę przed treścią")],
        key_findings=["a", "b", "c"],
        priority_fixes=[PriorityFix(what="x", where="00:30", why="y")],
    )


class FakeMessages:
    def __init__(self, script=None):
        self.calls = []
        self.script = script or []  # optional list of "ok" | "invalid" | "refusal"

    def parse(self, **kw):
        self.calls.append(kw)
        mode = self.script.pop(0) if self.script else "ok"
        schema = kw["output_format"]
        usage = SimpleNamespace(
            input_tokens=1000, output_tokens=200, cache_read_input_tokens=500, cache_creation_input_tokens=0
        )
        if mode == "refusal":
            return SimpleNamespace(
                parsed_output=None, content=[], usage=usage, stop_reason="refusal", model=kw["model"]
            )
        if mode == "invalid":
            text = SimpleNamespace(type="text", text='{"oops": 1}')
            return SimpleNamespace(
                parsed_output=None, content=[text], usage=usage, stop_reason="end_turn", model=kw["model"]
            )
        inst = _instance(schema)
        text = SimpleNamespace(type="text", text=inst.model_dump_json())
        return SimpleNamespace(
            parsed_output=inst, content=[text], usage=usage, stop_reason="end_turn", model=kw["model"]
        )


def fake_client(script=None):
    msgs = FakeMessages(script)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def test_cost():
    # 1M in + 1M out on Sonnet 5.5 = $2 + $10; cache read is 0.1x input price.
    assert llm.cost_usd("claude-sonnet-5-5", 1_000_000, 1_000_000) == 12.0
    assert llm.cost_usd("claude-sonnet-5-5", 0, 0, cache_read=1_000_000) == pytest.approx(0.2)


def test_call_structured_repairs_once():
    client, msgs = fake_client(["invalid", "ok"])
    res = llm.call_structured(
        client, model="claude-sonnet-5-5", system="s", content=[], schema=SummaryDiagnosis
    )
    assert res.parsed is not None and res.warning is None
    assert len(msgs.calls) == 2
    assert res.usage.input_tokens == 2000
    kw = msgs.calls[0]
    assert kw["fallbacks"] == "default" and llm.FALLBACK_BETA in kw["betas"]
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_call_structured_gives_up_with_raw():
    client, _ = fake_client(["invalid", "invalid"])
    res = llm.call_structured(client, model="m", system="s", content=[], schema=SummaryDiagnosis)
    assert res.parsed is None
    assert res.raw == '{"oops": 1}'
    assert "JSON" in res.warning


def test_refusal_is_not_retried():
    client, msgs = fake_client(["refusal"])
    res = llm.call_structured(client, model="m", system="s", content=[], schema=SummaryDiagnosis)
    assert res.parsed is None and "refusal" in res.warning
    assert len(msgs.calls) == 1


@pytest.fixture
def analysis(tmp_path):
    t = np.arange(0, 301, 1.0)
    r = base_decay(t) - sigmoid_step(t, 120, 0.08, 2) + sigmoid_step(t, 200, 0.04, 2)
    curve = tmp_path / "curve.csv"
    curve.write_text("t,retention\n" + "\n".join(f"{a},{b:.5f}" for a, b in zip(t, r, strict=True)))
    settings = Settings(VRA_DATA_DIR=tmp_path / "data")
    res = run_offline(
        settings, video=None, curve_file=curve, platform=Platform.youtube, title="Test", log=lambda _: None
    )
    meta = VideoMeta(title="Test", platform="youtube", format="video", duration=300.0)
    return settings, res, meta


def test_context_text_is_polish_and_complete(analysis):
    _, res, meta = analysis
    art = Artefacts.load(res.dir)
    drop = next(e for e in art.detection.events if e.kind == "drop")
    ctx = build_context(art, drop, PROFILES[Format.video])
    text = render_context_text(ctx, meta, ["01:00–01:30: tu działa"])
    assert "Zdarzenie drop_01 (drop)" in text
    assert "Krzywa (czas → retencja %)" in text
    assert "tu działa" in text
    assert ctx.frames == []  # no video in this test


def test_diagnosis_cache_report_and_db(analysis):
    settings, res, meta = analysis
    out = res.dir
    art = Artefacts.load(out)
    profile = PROFILES[Format.video]
    n_events = len(art.detection.events)

    p = plan(out, art, meta, profile, "claude-sonnet-5-5")
    assert len(p.items) == n_events and p.est_cost_usd > 0

    client, msgs = fake_client()
    d = run_diagnosis(
        out, art, meta, profile, model="claude-sonnet-5-5", effort="low", client=client, log=print
    )
    assert len(msgs.calls) == n_events + 1  # + summary
    assert set(d.entries) == {e.id for e in art.detection.events}
    assert all(e.result["event_id"] == eid for eid, e in d.entries.items() if e.kind != "hook")
    assert d.summary.result["key_findings"] == ["a", "b", "c"]
    assert msgs.calls[0]["output_config"] == {"effort": "low"}

    # Cached: no new calls, nothing left in the plan.
    client2, msgs2 = fake_client()
    run_diagnosis(out, art, meta, profile, model="claude-sonnet-5-5", effort="low", client=client2, log=print)
    assert msgs2.calls == []
    assert plan(out, art, meta, profile, "m", set(d.entries)).items == []

    manifest = json.loads((out / "analysis.json").read_text())
    html = render_report(out, manifest, load_diagnoses(out, "m")).read_text()
    assert "<svg" in html and 'href="#ev-drop_01"' in html and 'id="ev-drop_01"' in html
    assert "Prośba o łapkę" in html and "cta_engagement" in html and "Test" in html
    assert "Za długi wstęp" in html and "Zacznij od gameplayu" in html
    assert "Prośba o łapkę przed treścią" in html  # one-line note in the collapsed row
    assert '<details class="card" id="ev-drop_01">' in html

    # A summary cached under an older schema is regenerated, events are not.
    d.summary.result = {"key_findings": ["a"], "priority_fixes": []}
    from vra.analysis.diagnose import save_diagnoses

    save_diagnoses(out, d)
    client3, msgs3 = fake_client()
    run_diagnosis(out, art, meta, profile, model="claude-sonnet-5-5", effort="low", client=client3, log=print)
    assert len(msgs3.calls) == 1 and msgs3.calls[0]["output_format"] is SummaryDiagnosis

    conn = db.connect(settings.db_path)
    events = json.loads((out / "events.json").read_text())
    curve = json.loads((out / "curve.json").read_text())["raw"]
    video = {"id": manifest["id"], "platform": "youtube", "duration_s": 300.0}
    for _ in range(2):  # saving twice replaces, never duplicates
        db.save_analysis(
            conn,
            video=video,
            curve=curve,
            metrics={"x": 1.0},
            events=events["events"],
            diagnoses=d.model_dump(),
        )
    conn.close()
    conn = sqlite3.connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == n_events
    assert conn.execute("SELECT COUNT(*) FROM diagnoses").fetchone()[0] == n_events + 1
    n_tagged = conn.execute("SELECT COUNT(*) FROM tags WHERE tag = 'cta_engagement'").fetchone()[0]
    assert n_tagged == n_events - 1  # every event but the hook


def test_report_without_diagnoses(analysis):
    _, res, _ = analysis
    manifest = json.loads((res.dir / "analysis.json").read_text())
    html = render_report(res.dir, manifest, None).read_text()
    assert "Brak diagnozy AI" in html


def test_cli_dry_run_and_no_key(tmp_path, monkeypatch):
    from vra import cli
    from vra.config import get_settings

    t = np.arange(0, 121, 1.0)
    curve = tmp_path / "c.csv"
    curve.write_text(
        "t,retention\n" + "\n".join(f"{a},{b:.5f}" for a, b in zip(t, base_decay(t), strict=True))
    )
    monkeypatch.setenv("VRA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("VRA_LLM_BACKEND", "api")
    get_settings.cache_clear()
    try:
        runner = CliRunner()
        r = runner.invoke(cli.app, ["analyze", "--curve-file", str(curve), "--id", "x", "--dry-run"])
        assert r.exit_code == 0, r.output
        assert "szacunkowo $" in r.output and "--dry-run" in r.output
        assert (tmp_path / "data" / "x" / "report.html").exists()
        assert (tmp_path / "data" / "vra.sqlite").exists()

        r = runner.invoke(cli.app, ["analyze", "--curve-file", str(curve), "--id", "x"])
        assert r.exit_code == 0, r.output
        assert "Brak ANTHROPIC_API_KEY" in r.output

        r = runner.invoke(cli.app, ["report", "x"])
        assert r.exit_code == 0 and "Raport:" in r.output
    finally:
        get_settings.cache_clear()


FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
schema = json.loads(args[args.index("--json-schema") + 1])
msg = json.loads(sys.stdin.readline())
images = sum(1 for b in msg["message"]["content"] if b["type"] == "image")
log = os.environ["FAKE_CLAUDE_LOG"]
with open(log, "a") as fh:
    fh.write(json.dumps({"args": args, "images": images, "key": os.environ.get("ANTHROPIC_API_KEY"),
                         "cwd": os.getcwd()}) + "\n")
if os.environ.get("FAKE_CLAUDE_MODE") == "expired":
    err = "Failed to authenticate. API Error: 401 OAuth token expired"
    out = {"type": "result", "is_error": True, "result": err}
else:
    props = schema["properties"]
    hyp = [{"cause": "c", "confidence": "low", "evidence": ["00:01 x"]}]
    if "key_findings" in props:
        fix = {"what": "w", "where": "00:10", "why": "y"}
        data = {"content_style": "gameplay", "headline": "h", "tldr": ["a"],
                "quick_fixes": [{"when": "00:10", "action": "x"}],
                "event_notes": [], "key_findings": ["a", "b", "c"], "priority_fixes": [fix]}
    elif "promise" in props:
        data = {"promise": "p", "first_frame": "f", "first_sentence": "s", "pace": "t", "hypotheses": hyp,
                "fix_this_video": "x", "fix_next_time": "y", "tags": ["slow_pace"]}
    else:
        data = {"event_id": "e", "what_happens": "w", "hypotheses": hyp, "fix_this_video": "x",
                "fix_next_time": "y", "tags": ["natural_decay"]}
    print(json.dumps({"type": "assistant", "message": {"model": "claude-sonnet-5-5"}}))
    out = {"type": "result", "is_error": False, "result": "", "structured_output": data,
           "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 10}}
print(json.dumps(out))
"""


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    binary = tmp_path / "claude"
    binary.write_text(FAKE_CLAUDE)
    binary.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    return binary, log


def test_claude_code_backend_end_to_end(analysis, fake_claude, tmp_path):
    _, res, meta = analysis
    binary, log = fake_claude
    art = Artefacts.load(res.dir)
    client = llm.ClaudeCodeClient(str(binary))
    d = run_diagnosis(
        res.dir, art, meta, PROFILES[Format.video], model="claude-sonnet-5-5", effort="low",
        client=client, workers=3, log=print,
    )  # fmt: skip
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == len(art.detection.events) + 1
    assert all(c["key"] is None for c in calls)  # subscription, never the API key
    assert all(str(tmp_path) not in c["cwd"] and "analizator" not in c["cwd"] for c in calls)
    args = calls[0]["args"]
    assert (
        args[:2] == ["-p", "--input-format"] and "--tools" in args and args[args.index("--tools") + 1] == ""
    )
    assert args[args.index("--effort") + 1] == "low"
    assert d.backend == "claude-code"
    assert all(e.result is not None for e in d.entries.values())
    assert d.total.cost_usd == 0.0 and d.total.input_tokens > 0
    manifest = json.loads((res.dir / "analysis.json").read_text())
    html = render_report(res.dir, manifest, d).read_text()
    assert "w ramach subskrypcji Claude" in html


def test_claude_code_expired_login(analysis, fake_claude, monkeypatch):
    _, res, meta = analysis
    binary, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "expired")
    art = Artefacts.load(res.dir)
    with pytest.raises(llm.LLMError, match="claude auth login"):
        run_diagnosis(
            res.dir, art, meta, PROFILES[Format.video], model="m", effort="low",
            client=llm.ClaudeCodeClient(str(binary)), log=print,
        )  # fmt: skip
