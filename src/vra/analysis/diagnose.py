"""Diagnosis orchestration (SPEC 3.5): hook, events, summary -> data/<id>/diagnoses.json.

Each diagnosis is cached by event id, so re-runs only call the model for what is missing.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from vra.analysis import llm
from vra.analysis.context import (
    Artefacts,
    EventContext,
    VideoMeta,
    build_context,
    mmss,
    plateau_examples,
    render_context_text,
)
from vra.analysis.prompts import (
    EVENT_TASK,
    HOOK_BASE_TASK,
    HOOK_TASK,
    SUMMARY_TASK,
    SYSTEM_PROMPT,
    EventDiagnosis,
    HookDiagnosis,
    SummaryDiagnosis,
)
from vra.config import FormatProfile

Log = Callable[[str], None]

# Rough output size per call for the cost estimate (JSON + adaptive thinking).
EST_OUTPUT_TOKENS = 1500


class DiagnosisEntry(BaseModel):
    event_id: str
    kind: str
    result: dict | None = None  # validated JSON of the schema
    raw: str | None = None  # kept when validation failed
    warning: str | None = None
    model: str
    usage: llm.Usage
    created_at: str
    inputs_key: str | None = None  # hook only: hash of the hook base it was made with


def hooks_key(hooks: str | None) -> str:
    import hashlib

    return hashlib.sha256((hooks or "").encode()).hexdigest()[:12]


def is_fresh(entry: DiagnosisEntry | None, kind: str, meta: VideoMeta) -> bool:
    """A cached diagnosis is reused unless it is a hook made without the current hook base."""
    if entry is None or entry.result is None:
        return False
    if kind == "hook":
        return "alternative_hooks" in entry.result and entry.inputs_key == hooks_key(meta.hooks)
    return True


class Diagnoses(BaseModel):
    model: str
    backend: str = "api"  # "claude-code" = Claude subscription via `claude -p`
    entries: dict[str, DiagnosisEntry] = {}
    summary: DiagnosisEntry | None = None

    @property
    def total(self) -> llm.Usage:
        total = llm.Usage()
        for e in [*self.entries.values(), *([self.summary] if self.summary else [])]:
            total = total + e.usage
        return total


class Plan(BaseModel):
    """What a run would send: one item per call, with an estimate."""

    items: list[tuple[str, int, int]]  # (event id, frames, estimated input tokens)
    est_input_tokens: int
    est_output_tokens: int
    est_cost_usd: float


def _cost(usage: llm.Usage, backend: str) -> str:
    tokens = f"{usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens:,} tok."
    return f"{tokens}, subskrypcja" if backend == "claude-code" else f"{tokens}, ${usage.cost_usd:.4f}"


def _summary_valid(d: Diagnoses) -> bool:
    """A cached summary is reused only if it still matches the current schema."""
    if d.summary is None or d.summary.result is None:
        return False
    try:
        SummaryDiagnosis.model_validate(d.summary.result)
    except ValidationError:
        return False
    return True


def load_diagnoses(out: Path, model: str) -> Diagnoses:
    p = out / "diagnoses.json"
    if p.exists():
        return Diagnoses.model_validate_json(p.read_text(encoding="utf-8"))
    return Diagnoses(model=model)


def save_diagnoses(out: Path, d: Diagnoses) -> None:
    (out / "diagnoses.json").write_text(
        json.dumps(d.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _request(out: Path, ctx: EventContext, meta: VideoMeta, plateaus: list[str]) -> list[dict]:
    task = HOOK_TASK if ctx.event.kind == "hook" else EVENT_TASK[ctx.event.kind]
    if ctx.event.kind == "hook" and meta.hooks:
        task += "\n\n" + HOOK_BASE_TASK.format(hooks=meta.hooks)
    frames = [(f"Klatka {mmss(f.t)} ({f.t:.1f} s):", out / f.path) for f in ctx.frames]
    return llm.build_content(render_context_text(ctx, meta, plateaus), frames, task)


def _summary_request(art: Artefacts, meta: VideoMeta, d: Diagnoses) -> list[dict]:
    det = art.detection
    checkpoints = ", ".join(f"{k}: {v:.0%}" for k, v in det.hook.checkpoints.items())
    lines = [
        f"Tytuł: {meta.title or 'brak'}; platforma: {meta.platform}; długość: {mmss(meta.duration)}",
        f"Hook: {checkpoints}; strata w hooku {det.hook.loss_pp:.1f} p.p.",
        f"Średnia retencja: {det.average_retention:.0%}",
        "",
        "Diagnozy zdarzeń (JSON):",
    ]
    events = {e.id: e for e in det.events}
    for entry in d.entries.values():
        if entry.result:
            e = events.get(entry.event_id)
            when = f" {mmss(e.t_start)}–{mmss(e.t_end)}, {-e.loss_pp:+.1f} p.p." if e else ""
            lines.append(f"Zdarzenie {entry.event_id} ({entry.kind}{when}):")
            lines.append(json.dumps(entry.result, ensure_ascii=False))
    return [{"type": "text", "text": "\n".join(lines)}, {"type": "text", "text": SUMMARY_TASK}]


def contexts(art: Artefacts, profile: FormatProfile) -> list[EventContext]:
    return [build_context(art, e, profile) for e in art.detection.events]


def plan(
    out: Path,
    art: Artefacts,
    meta: VideoMeta,
    profile: FormatProfile,
    model: str,
    cached_ids: set[str] | None = None,
) -> Plan:
    """Estimate the calls still to make (events already diagnosed are skipped)."""
    plateaus = plateau_examples(art)
    items = []
    for ctx in contexts(art, profile):
        if ctx.event.id in (cached_ids or set()):
            continue
        content = _request(out, ctx, meta, plateaus)
        items.append((ctx.event.id, len(ctx.frames), llm.estimate_tokens(SYSTEM_PROMPT, content)))
    calls = len(items) + 1  # + summary
    est_in = sum(i[2] for i in items) + 1500  # summary: diagnoses as text
    est_out = calls * EST_OUTPUT_TOKENS
    return Plan(
        items=items,
        est_input_tokens=est_in,
        est_output_tokens=est_out,
        est_cost_usd=llm.estimate_cost(model, est_in, est_out),
    )


def run_diagnosis(
    out: Path,
    art: Artefacts,
    meta: VideoMeta,
    profile: FormatProfile,
    *,
    model: str,
    effort: str,
    client: Any,
    force: bool = False,
    workers: int = 1,
    log: Log = print,
) -> Diagnoses:
    d = load_diagnoses(out, model) if not force else Diagnoses(model=model)
    d.model = model
    d.backend = "claude-code" if isinstance(client, llm.ClaudeCodeClient) else "api"
    plateaus = plateau_examples(art)
    now = lambda: datetime.now(UTC).isoformat(timespec="seconds")  # noqa: E731

    todo = []
    for ctx in contexts(art, profile):
        if is_fresh(d.entries.get(ctx.event.id), ctx.event.kind, meta):
            log(f"  ↺ diagnoza {ctx.event.id} (cache)")
        else:
            todo.append(ctx)

    def diagnose_one(ctx: EventContext) -> DiagnosisEntry:
        schema = HookDiagnosis if ctx.event.kind == "hook" else EventDiagnosis
        res = llm.call_structured(
            client,
            model=model,
            system=SYSTEM_PROMPT,
            content=_request(out, ctx, meta, plateaus),
            schema=schema,
            effort=effort,
        )
        result = res.parsed.model_dump(mode="json") if res.parsed is not None else None
        if result is not None and schema is EventDiagnosis:
            result["event_id"] = ctx.event.id  # the id is ours, not the model's
        return DiagnosisEntry(
            event_id=ctx.event.id,
            kind=ctx.event.kind,
            result=result,
            raw=None if result is not None else res.raw,
            warning=res.warning,
            model=res.model,
            usage=res.usage,
            created_at=now(),
            inputs_key=hooks_key(meta.hooks) if ctx.event.kind == "hook" else None,
        )

    # Calls are independent; a few in parallel, each saved as soon as it is done.
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(diagnose_one, ctx): ctx for ctx in todo}
        error: Exception | None = None
        for fut in as_completed(futures):
            try:
                entry = fut.result()
            except llm.LLMError as e:
                error = error or e
                continue
            d.entries[entry.event_id] = entry
            status = "✓" if entry.result is not None else "⚠"
            warn = f" ({entry.warning})" if entry.warning else ""
            log(f"  {status} diagnoza {entry.event_id}: {_cost(entry.usage, d.backend)}{warn}")
            save_diagnoses(out, d)
        if error is not None:
            raise error
    changed = bool(todo)

    if changed or not _summary_valid(d):
        res = llm.call_structured(
            client,
            model=model,
            system=SYSTEM_PROMPT,
            content=_summary_request(art, meta, d),
            schema=SummaryDiagnosis,
            effort=effort,
        )
        d.summary = DiagnosisEntry(
            event_id="summary",
            kind="summary",
            result=res.parsed.model_dump(mode="json") if res.parsed is not None else None,
            raw=None if res.parsed is not None else res.raw,
            warning=res.warning,
            model=res.model,
            usage=res.usage,
            created_at=now(),
        )
        log(f"  ✓ podsumowanie: {_cost(res.usage, d.backend)}")
        save_diagnoses(out, d)
    else:
        log("  ↺ podsumowanie (cache)")
    return d
