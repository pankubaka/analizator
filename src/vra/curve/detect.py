"""Event detection on retention curves: hook, drops, spikes, plateaus, ending (SPEC 3.2).

Pure functions, no I/O. All retention values are fractions; *_pp fields are percentage points.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel
from scipy.signal import savgol_filter

from vra.config import Format, FormatProfile
from vra.curve.model import RetentionCurve

EventKind = Literal["hook", "drop", "spike", "plateau", "ending"]

# Loss rates below this (fraction per second, i.e. 0.01 pp/s) are treated as flat.
MIN_RATE = 1e-4
# Detected amplitudes must exceed this many noise sigmas (of a difference of two samples).
NOISE_SIGMAS = 3.0
# Mean relativeRetentionPerformance below this marks an event as underperforming (YouTube).
UNDERPERFORM_THRESHOLD = 0.35


class Event(BaseModel):
    id: str
    kind: EventKind
    t_start: float
    t_end: float
    window_start: float
    window_end: float
    retention_start: float
    retention_end: float
    loss_pp: float  # positive = viewers lost, negative = viewers gained
    excess_loss_pp: float | None = None  # loss above the typical (median) decay
    slope_ratio: float | None = None  # mean loss rate / median loss rate
    underperforms: bool | None = None  # YouTube relative retention clearly below similar videos


class HookMetrics(BaseModel):
    t_end: float
    loss_pp: float
    checkpoints: dict[str, float]  # label -> retention fraction


class Detection(BaseModel):
    format: Format
    duration: float
    grid_step_s: float
    smoothing_window_s: float
    median_loss_rate_pp_per_s: float
    noise_pp: float  # robust estimate of sample noise around the smoothed curve
    average_retention: float  # mean of the curve = average fraction watched
    hook: HookMetrics
    content_start: float
    content_end: float
    events: list[Event]


def smoothing_window_s(duration: float, fmt: Format) -> float:
    if fmt is Format.reel:
        return float(np.clip(duration * 0.05, 1.0, 3.0))
    return float(np.clip(duration * 0.02, 5.0, 15.0))


def smooth(r: np.ndarray, step: float, window_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Savitzky-Golay smoothing; returns (smoothed, derivative per second)."""
    n = len(r)
    win = round(window_s / step) | 1  # force odd
    win = max(5, win)
    if win > n:
        win = n if n % 2 == 1 else n - 1
    if win < 3:
        return r.copy(), np.gradient(r, step) if n > 1 else np.zeros_like(r)
    poly = min(2, win - 1)
    s = savgol_filter(r, win, poly, mode="interp")
    d = savgol_filter(r, win, poly, deriv=1, delta=step, mode="interp")
    return s, d


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Contiguous True runs as inclusive (start, end) index pairs."""
    runs: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def _merge(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] - 1 <= gap:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def _fmt_label(t: float) -> str:
    return f"{t:g}s"


def detect_events(curve: RetentionCurve, fmt: Format, profile: FormatProfile) -> Detection:
    """Detect events on a curve. The curve is resampled to the profile's grid first."""
    step = profile.grid_step_s
    rc = curve.resample(step)
    t = rc.t_array
    r = rc.r_array
    duration = rc.duration
    win_s = smoothing_window_s(duration, fmt)
    s, d = smooth(r, step, win_s)
    loss_rate = -d  # fraction per second, positive when viewers leave

    # Regions: hook | content | ending
    hook_end = min(profile.hook_max_s, profile.hook_fraction * duration)
    ending_len = min(profile.ending_max_s, profile.ending_fraction * duration)
    content_start = hook_end
    content_end = max(content_start, duration - ending_len)
    content = (t >= content_start) & (t <= content_end)
    if content.sum() < 3:
        content = np.ones_like(t, dtype=bool)

    noise = 1.4826 * float(np.median(np.abs((r - s) - np.median(r - s))))
    noise_floor_pp = NOISE_SIGMAS * np.sqrt(2) * noise * 100
    min_drop = max(profile.min_drop_pp, noise_floor_pp)
    min_spike = max(profile.min_spike_pp, noise_floor_pp)

    median_rate = float(np.median(loss_rate[content]))
    base_rate = max(median_rate, MIN_RATE)
    gap = round(profile.merge_gap_s / step)

    rel = np.asarray(rc.relative_performance) if rc.relative_performance is not None else None

    def make(kind: EventKind, a: int, b: int, use_smoothed: bool = True) -> Event:
        src = s if use_smoothed else r
        ts, te = float(t[a]), float(t[b])
        seg_len = te - ts
        loss = float(src[a] - src[b])
        under = None
        if rel is not None:
            under = bool(np.mean(rel[a : b + 1]) < UNDERPERFORM_THRESHOLD)
        return Event(
            id="",
            kind=kind,
            t_start=round(ts, 3),
            t_end=round(te, 3),
            window_start=round(max(0.0, ts - profile.event_window_pad_s), 3),
            window_end=round(min(duration, te + profile.event_window_pad_s), 3),
            retention_start=round(float(src[a]), 5),
            retention_end=round(float(src[b]), 5),
            loss_pp=round(loss * 100, 3),
            excess_loss_pp=round((loss - median_rate * seg_len) * 100, 3),
            slope_ratio=round(float(np.mean(loss_rate[a : b + 1])) / base_rate, 3),
            underperforms=under,
        )

    # Drops: loss rate well above the median, with enough loss beyond normal decay.
    drop_mask = content & (loss_rate > profile.drop_k * base_rate)
    drops = [
        e
        for a, b in _merge(_runs(drop_mask), gap)
        if (e := make("drop", a, b)).excess_loss_pp >= min_drop
    ]

    # Spikes: retention going up (rewatches / seeking to this moment).
    spike_mask = (d > MIN_RATE) & (t > 0)
    spikes = [
        e
        for a, b in _merge(_runs(spike_mask), gap)
        if -(e := make("spike", a, b)).loss_pp >= min_spike
    ]

    # Plateaus: long, very flat stretches = what works.
    min_plateau = max(profile.min_plateau_s, profile.ending_fraction * duration)
    flat_mask = content & (np.abs(d) <= profile.plateau_slope_factor * base_rate)
    plateaus = [
        make("plateau", a, b)
        for a, b in _merge(_runs(flat_mask), max(1, gap // 2))
        if (t[b] - t[a]) >= min_plateau
    ]
    plateaus.sort(key=lambda e: e.t_end - e.t_start, reverse=True)
    plateaus = plateaus[: profile.max_plateaus]

    ranked = sorted(drops + spikes, key=lambda e: abs(e.excess_loss_pp or e.loss_pp), reverse=True)
    ranked = ranked[: profile.max_events]

    # Hook and ending use the unsmoothed (resampled) curve: smoothing distorts the edges.
    i_hook = int(np.searchsorted(t, hook_end, side="right") - 1)
    hook_event = make("hook", 0, max(i_hook, 1), use_smoothed=False)
    hook_event.slope_ratio = None
    i_end = int(np.searchsorted(t, content_end, side="left"))
    i_end = min(i_end, len(t) - 2)
    ending_event = make("ending", i_end, len(t) - 1, use_smoothed=False)
    ending_event.slope_ratio = None

    checkpoints = [c for c in profile.hook_checkpoints_s if c <= duration]
    labels = {_fmt_label(c): c for c in checkpoints}
    if fmt is Format.reel:
        labels["50%"] = duration / 2
    hook = HookMetrics(
        t_end=round(hook_end, 3),
        loss_pp=hook_event.loss_pp,
        checkpoints={k: round(float(np.interp(v, t, r)), 5) for k, v in labels.items()},
    )

    events = [hook_event, *ranked, *plateaus, ending_event]
    events.sort(key=lambda e: (e.t_start, e.kind != "hook"))
    counters: dict[str, int] = {}
    for e in events:
        if e.kind in ("hook", "ending"):
            e.id = e.kind
        else:
            counters[e.kind] = counters.get(e.kind, 0) + 1
            e.id = f"{e.kind}_{counters[e.kind]:02d}"

    return Detection(
        format=fmt,
        duration=duration,
        grid_step_s=step,
        smoothing_window_s=win_s,
        median_loss_rate_pp_per_s=round(median_rate * 100, 5),
        noise_pp=round(noise * 100, 4),
        average_retention=round(float(np.trapezoid(r, t) / duration), 5) if duration else 0.0,
        hook=hook,
        content_start=round(content_start, 3),
        content_end=round(content_end, 3),
        events=events,
    )


def curve_payload(curve: RetentionCurve, fmt: Format, profile: FormatProfile) -> dict:
    """Resampled + smoothed curve with slope, for `curve.json`."""
    rc = curve.resample(profile.grid_step_s)
    s, d = smooth(rc.r_array, profile.grid_step_s, smoothing_window_s(rc.duration, fmt))
    return {
        "raw": curve.model_dump(),
        "resampled": rc.model_dump(),
        "smoothed": np.round(s, 6).tolist(),
        "slope": np.round(d, 7).tolist(),
    }
