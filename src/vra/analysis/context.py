"""Context packages for each event (SPEC 3.4): curve, frames, transcript, OCR, cuts, audio, metadata.

Pure functions over the artefacts written by the offline pipeline; no network.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from vra.config import FormatProfile
from vra.curve.detect import Detection, Event
from vra.media.audio import AudioAnalysis
from vra.media.frames import Frame, FrameIndex
from vra.media.ocr import OcrResult
from vra.media.scenes import Scenes, ShotStats, shot_stats
from vra.media.transcribe import Transcript


class VideoMeta(BaseModel):
    title: str | None = None
    platform: str
    format: str
    duration: float
    profile: dict | None = None
    metrics: dict[str, float] = {}
    hooks: str | None = None  # the creator's hook base (free text), used for the hook only


METRIC_LABELS = {
    "views": "wyświetlenia",
    "reach": "zasięg",
    "saved": "zapisania",
    "shares": "udostępnienia",
    "ig_reels_avg_watch_time_s": "średni czas oglądania (s)",
    "avg_watch_time_s": "średni czas oglądania (s)",
    "ig_reels_video_view_total_time_s": "łączny czas oglądania (s)",
}


class FrameRef(BaseModel):
    t: float
    path: str  # relative to the analysis directory


class EventContext(BaseModel):
    event: Event
    curve_points: list[tuple[float, float]]  # (t, retention %) inside the window
    median_loss_pp_per_s: float
    transcript_before: str
    transcript_window: str
    ocr_text: list[str]
    shots_window: ShotStats | None = None
    shots_global: ShotStats | None = None
    audio_window_db: float | None = None
    audio_global_db: float | None = None
    silences: list[tuple[float, float]] = []
    frames: list[FrameRef]


class Artefacts(BaseModel):
    """Everything the offline pipeline produced; missing steps are None."""

    detection: Detection
    curve_t: list[float]
    curve_r: list[float]
    frames: FrameIndex | None = None
    transcript: Transcript | None = None
    ocr: OcrResult | None = None
    scenes: Scenes | None = None
    audio: AudioAnalysis | None = None

    @classmethod
    def load(cls, out: Path) -> Artefacts:
        def opt(name: str, model: type[BaseModel]):
            p = out / name
            return model.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None

        detection = Detection.model_validate_json((out / "events.json").read_text(encoding="utf-8"))
        curve = json.loads((out / "curve.json").read_text(encoding="utf-8"))
        return cls(
            detection=detection,
            curve_t=curve["resampled"]["t"],
            curve_r=curve["resampled"]["retention"],
            frames=opt("frames/index.json", FrameIndex),
            transcript=opt("transcript.json", Transcript),
            ocr=opt("ocr.json", OcrResult),
            scenes=opt("scenes.json", Scenes),
            audio=opt("audio.json", AudioAnalysis),
        )


def mmss(t: float) -> str:
    m, s = divmod(round(t), 60)
    return f"{int(m):02d}:{int(s):02d}"


def _sample(frames: list[Frame], n: int) -> list[Frame]:
    if len(frames) <= n:
        return frames
    idx = np.linspace(0, len(frames) - 1, n).round().astype(int)
    return [frames[i] for i in sorted(set(idx.tolist()))]


def event_frames(index: FrameIndex | None, event: Event, max_frames: int) -> list[FrameRef]:
    """Dense window frames when extracted, otherwise index frames inside the window."""
    if index is None:
        return []
    frames = index.windows.get(event.id) or [
        f for f in index.frames if event.window_start <= f.t <= event.window_end
    ]
    return [FrameRef(t=f.t, path=f"frames/{f.file}") for f in _sample(frames, max_frames)]


def build_context(
    art: Artefacts, event: Event, profile: FormatProfile, max_frames: int | None = None
) -> EventContext:
    a, b = event.window_start, event.window_end
    if event.kind == "hook":
        a, b = 0.0, event.t_end
    t = np.asarray(art.curve_t)
    r = np.asarray(art.curve_r)
    inside = (t >= a) & (t <= b)
    # Keep the prompt short: at most ~40 curve points per window.
    stride = max(1, int(inside.sum() // 40))
    points = [
        (round(float(x), 2), round(float(y) * 100, 1)) for x, y in zip(t[inside], r[inside], strict=True)
    ]
    points = points[::stride]

    tr = art.transcript
    before = tr.text_between(max(0.0, a - profile.transcript_lookback_s), a) if tr else ""
    window = tr.text_between(a, b) if tr else ""

    ocr_text: list[str] = []
    if art.ocr:
        for span in art.ocr.spans:
            if span.end >= a and span.start <= b and span.text not in ocr_text:
                ocr_text.append(span.text)

    shots_window = shots_global = None
    if art.scenes:
        shots_window = shot_stats(art.scenes.cuts, a, b)
        shots_global = art.scenes.stats

    audio_window = audio_global = None
    silences: list[tuple[float, float]] = []
    if art.audio and art.audio.t:
        at = np.asarray(art.audio.t)
        db = np.asarray(art.audio.rms_db)
        sel = (at >= a) & (at <= b)
        if sel.any():
            audio_window = round(float(np.mean(db[sel])), 1)
        audio_global = round(art.audio.mean_db, 1)
        silences = [(s.start, s.end) for s in art.audio.silences if s.end >= a and s.start <= b]

    n = max_frames or profile.max_frames_per_window
    frames = (
        event_frames(art.frames, event, n)
        if event.kind != "hook"
        else hook_frames(art.frames, event.t_end, n)
    )
    return EventContext(
        event=event,
        curve_points=points,
        median_loss_pp_per_s=art.detection.median_loss_rate_pp_per_s,
        transcript_before=before,
        transcript_window=window,
        ocr_text=ocr_text[:20],
        shots_window=shots_window,
        shots_global=shots_global,
        audio_window_db=audio_window,
        audio_global_db=audio_global,
        silences=silences,
        frames=frames,
    )


def hook_frames(index: FrameIndex | None, hook_end: float, n: int) -> list[FrameRef]:
    if index is None:
        return []
    frames = [f for f in index.frames if f.t <= hook_end]
    return [FrameRef(t=f.t, path=f"frames/{f.file}") for f in _sample(frames, n)]


def plateau_examples(art: Artefacts, limit_chars: int = 300) -> list[str]:
    """Short descriptions of plateaus (what works), used as counter-examples in prompts."""
    out = []
    for e in art.detection.events:
        if e.kind != "plateau":
            continue
        text = art.transcript.text_between(e.t_start, e.t_end) if art.transcript else ""
        out.append(f"{mmss(e.t_start)}–{mmss(e.t_end)}: {text[:limit_chars]}")
    return out


def _shots(s: ShotStats | None) -> str:
    if s is None:
        return "brak danych"
    return f"{s.cuts} cięć, średnie ujęcie {s.mean_shot_s:.1f} s, najdłuższe {s.longest_shot_s:.1f} s"


def render_context_text(ctx: EventContext, meta: VideoMeta, plateaus: list[str]) -> str:
    """The text part of the user message (Polish), frames are attached separately."""
    e = ctx.event
    lines = [
        "## Materiał",
        f"Tytuł: {meta.title or 'brak'}",
        f"Platforma: {meta.platform}, format: {meta.format}, długość: {mmss(meta.duration)}",
    ]
    if meta.metrics:
        from vra.sources.stats import describe

        lines.append("Statystyki materiału: " + describe(meta.metrics))
    if meta.profile:
        lines.append("Profil kanału:")
        lines += [f"- {k}: {v}" for k, v in meta.profile.items() if k != "name"]
    lines += [
        "",
        f"## Zdarzenie {e.id} ({e.kind})",
        f"Odcinek: {mmss(e.t_start)}–{mmss(e.t_end)}, "
        f"okno analizy: {mmss(e.window_start)}–{mmss(e.window_end)}",
        f"Retencja: {e.retention_start * 100:.1f}% → {e.retention_end * 100:.1f}% ({-e.loss_pp:+.1f} p.p.)",
    ]
    if e.excess_loss_pp is not None and e.kind != "hook":
        lines.append(f"Strata ponad normalny odpływ: {e.excess_loss_pp:.1f} p.p.")
    if e.slope_ratio is not None:
        lines.append(f"Tempo odpływu vs. mediana filmu: {e.slope_ratio:.1f}×")
    lines.append(f"Mediana odpływu w filmie: {ctx.median_loss_pp_per_s:.3f} p.p./s")
    if e.underperforms:
        lines.append("YouTube: w tym miejscu film wypada wyraźnie gorzej niż podobne filmy.")
    lines.append(
        "Krzywa (czas → retencja %): " + ", ".join(f"{mmss(x)} {y:.1f}" for x, y in ctx.curve_points)
    )
    lines += [
        "",
        "## Transkrypcja",
        f"Przed oknem (kontekst): {ctx.transcript_before or '—'}",
        f"W oknie: {ctx.transcript_window or '— (brak mowy)'}",
        "",
        "## Tekst na ekranie (OCR)",
        "; ".join(ctx.ocr_text) if ctx.ocr_text else "—",
        "",
        "## Montaż",
        f"W oknie: {_shots(ctx.shots_window)}",
        f"Cały film: {_shots(ctx.shots_global)}",
        "",
        "## Audio",
        f"Średni poziom w oknie: {ctx.audio_window_db if ctx.audio_window_db is not None else '—'} dBFS "
        f"(cały film: {ctx.audio_global_db if ctx.audio_global_db is not None else '—'} dBFS)",
    ]
    if ctx.silences:
        lines.append("Cisza: " + ", ".join(f"{mmss(a)}–{mmss(b)}" for a, b in ctx.silences))
    if plateaus and e.kind != "plateau":
        lines += ["", "## Fragmenty, w których widzowie zostają (plateau)", *plateaus]
    lines += ["", "## Klatki", "Poniżej klatki z okna, każda poprzedzona timestampem."]
    return "\n".join(lines)
