"""HTML report (SPEC 3.6): a single self-contained file in data/<id>/report.html.

The curve is drawn as inline SVG; frame thumbnails use paths relative to the analysis directory.
"""

from __future__ import annotations

import json
from pathlib import Path

from jinja2 import Environment, PackageLoader
from pydantic import BaseModel

from vra.analysis.context import Artefacts, build_context, mmss
from vra.analysis.diagnose import Diagnoses
from vra.config import PROFILES, Format

W, H = 960, 280
PAD_L, PAD_R, PAD_T, PAD_B = 48, 16, 16, 28

KIND_LABELS = {
    "hook": "Hook",
    "drop": "Spadek",
    "spike": "Wzrost",
    "plateau": "Plateau",
    "ending": "Końcówka",
}
CONFIDENCE_LABELS = {"low": "niska", "medium": "średnia", "high": "wysoka"}


class Chart(BaseModel):
    width: int = W
    height: int = H
    raw_path: str
    smooth_path: str
    bands: list[dict]
    x_ticks: list[dict]
    y_ticks: list[dict]


def _scale(duration: float, y_max: float):
    def sx(t: float) -> float:
        return PAD_L + (W - PAD_L - PAD_R) * (t / duration if duration else 0)

    def sy(r: float) -> float:
        return PAD_T + (H - PAD_T - PAD_B) * (1 - r / y_max)

    return sx, sy


def _path(ts: list[float], rs: list[float], sx, sy) -> str:
    return " ".join(
        f"{'M' if i == 0 else 'L'}{sx(t):.1f},{sy(r):.1f}"
        for i, (t, r) in enumerate(zip(ts, rs, strict=True))
    )


def build_chart(
    t: list[float], raw: list[float], smooth: list[float], events: list, duration: float
) -> Chart:
    y_max = max(1.0, max(raw + smooth, default=1.0)) * 1.05
    sx, sy = _scale(duration, y_max)
    bands = []
    for e in events:
        x0, x1 = sx(e.t_start), sx(e.t_end)
        bands.append(
            {
                "id": e.id,
                "kind": e.kind,
                "x": round(x0, 1),
                "w": round(max(2.0, x1 - x0), 1),
                "label": f"{KIND_LABELS.get(e.kind, e.kind)} {mmss(e.t_start)}–{mmss(e.t_end)}: "
                f"{-e.loss_pp:+.1f} p.p.",
            }
        )
    step = 60 if duration > 240 else 30 if duration > 90 else 10 if duration > 20 else 1
    x_ticks = [{"x": round(sx(v), 1), "label": mmss(v)} for v in range(0, int(duration) + 1, step)]
    y_ticks = [{"y": round(sy(v / 100), 1), "label": f"{v}%"} for v in range(0, int(y_max * 100) + 1, 20)]
    return Chart(
        raw_path=_path(t, raw, sx, sy),
        smooth_path=_path(t, smooth, sx, sy),
        bands=bands,
        x_ticks=x_ticks,
        y_ticks=y_ticks,
    )


def _fallback_note(result: dict | None, limit: int = 110) -> str:
    """One line for the collapsed row when the summary has no note for this event."""
    if not result or not result.get("hypotheses"):
        return ""
    cause = result["hypotheses"][0]["cause"].split(". ")[0]
    return cause if len(cause) <= limit else cause[: limit - 1].rsplit(" ", 1)[0] + "…"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Polish plural: 1 materiał, 2 materiały, 5 materiałów (12-14 take the 'many' form)."""
    if n == 1:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"


def _env() -> Environment:
    env = Environment(loader=PackageLoader("vra.report", "templates"), autoescape=True)
    env.filters["mmss"] = mmss
    env.filters["plural"] = plural
    env.filters["pct"] = lambda v: f"{v * 100:.0f}%"
    return env


def render_report(out: Path, manifest: dict, diagnoses: Diagnoses | None) -> Path:
    art = Artefacts.load(out)
    det = art.detection
    curve = json.loads((out / "curve.json").read_text(encoding="utf-8"))
    profile = PROFILES[Format(manifest["format"])]
    chart = build_chart(
        curve["resampled"]["t"], curve["resampled"]["retention"], curve["smoothed"], det.events, det.duration
    )

    summary = diagnoses.summary.result if diagnoses and diagnoses.summary else None
    notes = {n["event_id"]: n["note"] for n in (summary or {}).get("event_notes", [])}
    cards = []
    hook_card = None
    for e in det.events:
        ctx = build_context(art, e, profile)
        entry = diagnoses.entries.get(e.id) if diagnoses else None
        card = {
            "event": e,
            "label": KIND_LABELS.get(e.kind, e.kind),
            "frames": ctx.frames,
            "quote": ctx.transcript_window,
            "ocr": ctx.ocr_text,
            "shots": ctx.shots_window,
            "diagnosis": entry.result if entry else None,
            "warning": entry.warning if entry else None,
            "raw": entry.raw if entry else None,
            "note": notes.get(e.id) or _fallback_note(entry.result if entry else None),
        }
        if e.kind == "hook":
            hook_card = card
        else:
            cards.append(card)

    usage = diagnoses.total if diagnoses else None
    avg_watch_s = det.average_retention * det.duration
    curve_img = None
    if (out / "curve_image.json").exists():
        from vra.sources.curve_from_image import ImageCurveRecord, overlay_points

        rec = ImageCurveRecord.model_validate_json((out / "curve_image.json").read_text(encoding="utf-8"))
        curve_img = {
            "image": rec.image,
            "points": overlay_points(rec.reading),
            "warnings": rec.check.warnings,
            "check": rec.check,
            "notes": rec.reading.notes,
        }
    metrics = manifest.get("metrics") or {}
    from vra.sources.stats import normalize, rows, with_rates

    stats_rows = rows(with_rates({**normalize(metrics), **{k: v for k, v in metrics.items() if "_vs_" in k}}))
    html = (
        _env()
        .get_template("report.html.j2")
        .render(
            m=manifest,
            det=det,
            chart=chart,
            hook=hook_card,
            cards=cards,
            summary=summary,
            usage=usage,
            model=diagnoses.model if diagnoses else None,
            backend=diagnoses.backend if diagnoses else None,
            avg_watch_s=avg_watch_s,
            curve_img=curve_img,
            metrics=metrics,
            stats_rows=stats_rows,
            confidence=CONFIDENCE_LABELS,
        )
    )
    dst = out / "report.html"
    dst.write_text(html, encoding="utf-8")
    return dst
