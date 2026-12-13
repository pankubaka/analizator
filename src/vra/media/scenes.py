"""Cut detection (PySceneDetect ContentDetector) and shot-length statistics."""

from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
from pydantic import BaseModel


class Shot(BaseModel):
    start: float
    end: float

    @property
    def length(self) -> float:
        return self.end - self.start


class ShotStats(BaseModel):
    cuts: int
    shots: int
    mean_shot_s: float
    longest_shot_s: float


class Scenes(BaseModel):
    detector: str
    threshold: float
    shots: list[Shot]
    cuts: list[float]
    stats: ShotStats


def shots_from_cuts(cuts: list[float], duration: float) -> list[Shot]:
    bounds = [0.0, *sorted(c for c in cuts if 0.0 < c < duration), duration]
    return [Shot(start=round(a, 3), end=round(b, 3)) for a, b in itertools.pairwise(bounds)]


def shot_stats(cuts: list[float], start: float, end: float) -> ShotStats:
    """Cut count and shot lengths inside [start, end]; shots are clipped to the window."""
    inside = sorted(c for c in cuts if start < c < end)
    bounds = [start, *inside, end]
    lengths = np.diff(bounds) if end > start else np.array([0.0])
    return ShotStats(
        cuts=len(inside),
        shots=len(lengths),
        mean_shot_s=round(float(np.mean(lengths)), 3),
        longest_shot_s=round(float(np.max(lengths)), 3),
    )


def detect_scenes(video: Path, duration: float, threshold: float = 27.0) -> Scenes:
    from scenedetect import ContentDetector, detect  # heavy import (OpenCV)

    scene_list = detect(str(video), ContentDetector(threshold=threshold))
    cuts = [round(start.seconds, 3) for start, _ in scene_list[1:]]
    return Scenes(
        detector="ContentDetector",
        threshold=threshold,
        shots=shots_from_cuts(cuts, duration),
        cuts=cuts,
        stats=shot_stats(cuts, 0.0, duration),
    )
