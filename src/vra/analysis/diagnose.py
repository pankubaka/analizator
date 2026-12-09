"""Diagnosis orchestration (SPEC 3.5): hook, events, summary -> data/<id>/diagnoses.json.

Each diagnosis is cached by event id, so re-runs only call the model for what is missing.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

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


class Diagnoses(BaseModel):
    model: str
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
    for entry in d.entries.values():
        if entry.result:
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
    log: Log = print,
) -> Diagnoses:
    d = load_diagnoses(out, model) if not force else Diagnoses(model=model)
    plateaus = plateau_examples(art)
    now = lambda: datetime.now(UTC).isoformat(timespec="seconds")  # noqa: E731

    changed = False
    for ctx in contexts(art, profile):
        eid = ctx.event.id
        if eid in d.entries and d.entries[eid].result is not None:
            log(f"  ↺ diagnoza {eid} (cache)")
            continue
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
            result["event_id"] = eid  # the id is ours, not the model's
        d.entries[eid] = DiagnosisEntry(
            event_id=eid,
            kind=ctx.event.kind,
            result=result,
            raw=None if result is not None else res.raw,
            warning=res.warning,
            model=res.model,
            usage=res.usage,
            created_at=now(),
        )
        changed = True
        status = "✓" if result is not None else "⚠"
        warn = f" ({res.warning})" if res.warning else ""
        log(f"  {status} diagnoza {eid}: ${res.usage.cost_usd:.4f}{warn}")
        save_diagnoses(out, d)

    if changed or d.summary is None or d.summary.result is None:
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
        log(f"  ✓ podsumowanie: ${res.usage.cost_usd:.4f}")
        save_diagnoses(out, d)
    else:
        log("  ↺ podsumowanie (cache)")
    return d
