"""Audio loudness: RMS in short windows, silence detection, sudden level changes."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from pydantic import BaseModel

from vra.media.ffmpeg import ffmpeg

SAMPLE_RATE = 16_000
DB_FLOOR = -100.0


class Span(BaseModel):
    start: float
    end: float


class LevelJump(BaseModel):
    t: float
    delta_db: float


class AudioAnalysis(BaseModel):
    window_s: float
    t: list[float]  # window start times
    rms_db: list[float]  # dBFS per window
    mean_db: float
    silence_threshold_db: float
    silences: list[Span]
    jumps: list[LevelJump]


def load_mono(video: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Decode the audio track to mono float32 PCM via ffmpeg."""
    proc = ffmpeg(
        ["-i", str(video), "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "pipe:1"],
        capture_bytes=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32)


def rms_db(samples: np.ndarray, sample_rate: int, window_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Per-window RMS in dBFS. Returns (window start times, levels)."""
    win = max(1, round(window_s * sample_rate))
    n = int(np.ceil(len(samples) / win)) if len(samples) else 0
    if n == 0:
        return np.zeros(0), np.zeros(0)
    padded = np.zeros(n * win, dtype=np.float64)
    padded[: len(samples)] = samples
    frames = padded.reshape(n, win)
    # The last window is only partly filled: average over real samples.
    counts = np.full(n, win, dtype=float)
    counts[-1] = len(samples) - (n - 1) * win
    rms = np.sqrt((frames**2).sum(axis=1) / counts)
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(rms)
    db = np.maximum(db, DB_FLOOR)
    t = np.arange(n) * window_s
    return t, db


def find_silences(
    t: np.ndarray, db: np.ndarray, window_s: float, threshold_db: float, min_len_s: float
) -> list[Span]:
    spans: list[Span] = []
    start = None
    for ti, level in zip(t, db, strict=False):
        if level < threshold_db and start is None:
            start = ti
        elif level >= threshold_db and start is not None:
            if ti - start >= min_len_s:
                spans.append(Span(start=round(float(start), 3), end=round(float(ti), 3)))
            start = None
    if start is not None and len(t):
        end = float(t[-1]) + window_s
        if end - start >= min_len_s:
            spans.append(Span(start=round(float(start), 3), end=round(end, 3)))
    return spans


def find_jumps(t: np.ndarray, db: np.ndarray, min_delta_db: float) -> list[LevelJump]:
    if len(db) < 2:
        return []
    delta = np.diff(db)
    idx = np.nonzero(np.abs(delta) >= min_delta_db)[0]
    return [LevelJump(t=round(float(t[i + 1]), 3), delta_db=round(float(delta[i]), 2)) for i in idx]


def analyze_samples(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    window_s: float = 0.5,
    silence_db: float = -45.0,
    min_silence_s: float = 1.0,
    jump_db: float = 10.0,
) -> AudioAnalysis:
    t, db = rms_db(samples, sample_rate, window_s)
    return AudioAnalysis(
        window_s=window_s,
        t=np.round(t, 3).tolist(),
        rms_db=np.round(db, 2).tolist(),
        mean_db=round(float(np.mean(db)), 2) if len(db) else DB_FLOOR,
        silence_threshold_db=silence_db,
        silences=find_silences(t, db, window_s, silence_db, min_silence_s),
        jumps=find_jumps(t, db, jump_db),
    )


def analyze_audio(video: Path, window_s: float = 0.5) -> AudioAnalysis:
    return analyze_samples(load_mono(video), SAMPLE_RATE, window_s)
