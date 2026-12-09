"""Retention curve model and loaders for offline curve files (JSON / CSV)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
from pydantic import BaseModel, model_validator

# Column / key aliases accepted in curve files.
TIME_KEYS = ("t", "t_s", "time", "seconds", "second", "sec")
# YouTube Studio "Advanced mode" exports (PL / EN UI) use positions 0..99 in percent.
RATIO_KEYS = (
    "ratio",
    "elapsed_ratio",
    "elapsedvideotimeratio",
    "position",
    "x",
    "pozycja_filmu_(%)",
    "video_position_(%)",
)
RETENTION_KEYS = (
    "retention",
    "audiencewatchratio",
    "watch_ratio",
    "value",
    "y",
    "retention_pct",
    "bezwzględny_wskaźnik_utrzymania_uwagi_odbiorców_(%)",
    "absolute_audience_retention_(%)",
)
RELPERF_KEYS = ("relative_performance", "relativeretentionperformance", "relperf")

# Values above this are treated as percentages (YouTube's audienceWatchRatio can exceed 1
# because of rewatches, but never by this much).
PERCENT_THRESHOLD = 5.0


class RetentionCurve(BaseModel):
    """Retention as a fraction of viewers (can exceed 1 for rewatches) over time in seconds."""

    t: list[float]
    retention: list[float]
    source: str = "file"
    duration: float
    relative_performance: list[float] | None = None

    @model_validator(mode="after")
    def _check(self) -> RetentionCurve:
        if len(self.t) != len(self.retention):
            raise ValueError("t and retention must have equal length")
        if len(self.t) < 2:
            raise ValueError("curve needs at least 2 points")
        if self.relative_performance is not None and len(self.relative_performance) != len(self.t):
            raise ValueError("relative_performance must match t length")
        if any(b < a for a, b in zip(self.t, self.t[1:], strict=False)):
            raise ValueError("t must be non-decreasing")
        return self

    @property
    def t_array(self) -> np.ndarray:
        return np.asarray(self.t, dtype=float)

    @property
    def r_array(self) -> np.ndarray:
        return np.asarray(self.retention, dtype=float)

    def value_at(self, t: float) -> float:
        return float(np.interp(t, self.t_array, self.r_array))

    def resample(self, step: float) -> RetentionCurve:
        """Linear interpolation onto a regular grid 0..duration with the given step."""
        grid = np.arange(0.0, self.duration + step / 2, step)
        grid = grid[grid <= self.duration + 1e-9]
        r = np.interp(grid, self.t_array, self.r_array)
        rel = None
        if self.relative_performance is not None:
            rel = np.interp(grid, self.t_array, np.asarray(self.relative_performance)).tolist()
        return RetentionCurve(
            t=np.round(grid, 4).tolist(),
            retention=r.tolist(),
            source=self.source,
            duration=self.duration,
            relative_performance=rel,
        )


def _norm(key: str) -> str:
    return key.strip().lower().replace(" ", "_")


def _pick(row_keys: list[str], aliases: tuple[str, ...]) -> str | None:
    norm = {_norm(k): k for k in row_keys}
    for alias in aliases:
        if alias in norm:
            return norm[alias]
    return None


def _from_rows(rows: list[dict], duration: float | None, source: str) -> RetentionCurve:
    if not rows:
        raise ValueError("curve file has no data points")
    keys = list(rows[0].keys())
    t_key = _pick(keys, TIME_KEYS)
    ratio_key = _pick(keys, RATIO_KEYS)
    r_key = _pick(keys, RETENTION_KEYS)
    rel_key = _pick(keys, RELPERF_KEYS)
    if r_key is None:
        raise ValueError(f"no retention column found (expected one of {RETENTION_KEYS})")
    if t_key is None and ratio_key is None:
        raise ValueError(f"no time column found (expected one of {TIME_KEYS + RATIO_KEYS})")

    r = np.array([float(row[r_key]) for row in rows])
    if _norm(r_key).endswith(("pct", "(%)")) or np.nanmax(r) > PERCENT_THRESHOLD:
        r = r / 100.0

    if t_key is not None:
        t = np.array([float(row[t_key]) for row in rows])
    else:
        ratios = np.array([float(row[ratio_key]) for row in rows])
        if _norm(ratio_key).endswith("(%)") or np.nanmax(ratios) > PERCENT_THRESHOLD:
            ratios = ratios / 100.0
        if duration is None:
            raise ValueError("curve uses relative positions; video duration is required")
        t = ratios * duration

    rel = [float(row[rel_key]) for row in rows] if rel_key else None
    order = np.argsort(t, kind="stable")
    t, r = t[order], r[order]
    if rel is not None:
        rel = [rel[i] for i in order]

    dur = float(duration) if duration is not None else float(t[-1])
    return RetentionCurve(
        t=t.tolist(), retention=r.tolist(), source=source, duration=dur, relative_performance=rel
    )


def load_curve_file(path: Path, duration: float | None = None) -> RetentionCurve:
    """Load a retention curve from JSON or CSV.

    Accepted shapes:
    - JSON object with parallel arrays: {"t": [...], "retention": [...], "duration": 120}
    - JSON object {"points": [{"t": 0, "retention": 1.0}, ...]} or a bare list of such points
    - CSV with a header row using any alias from TIME_KEYS/RATIO_KEYS and RETENTION_KEYS
    Positions given as ratios (0..1, e.g. YouTube elapsedVideoTimeRatio) need `duration`.
    Retention in percent (values > 5) is converted to fractions.
    """
    path = Path(path)
    source = f"file:{path.name}"
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        return _from_rows(rows, duration, source)

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        duration = data.get("duration", data.get("duration_s", duration))
        source = data.get("source", source)
        if "points" in data:
            rows = data["points"]
        else:
            arrays = {k: v for k, v in data.items() if isinstance(v, list)}
            n = len(next(iter(arrays.values()))) if arrays else 0
            rows = [{k: v[i] for k, v in arrays.items()} for i in range(n)]
    elif isinstance(data, list):
        rows = data
    else:
        raise ValueError("unsupported JSON curve format")
    return _from_rows(rows, duration, source)
