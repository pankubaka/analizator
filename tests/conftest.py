import shutil

import numpy as np
import pytest

from vra.curve.model import RetentionCurve

requires_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="ffmpeg not installed"
)


def make_curve(t: np.ndarray, r: np.ndarray, rel: np.ndarray | None = None) -> RetentionCurve:
    return RetentionCurve(
        t=t.tolist(),
        retention=r.tolist(),
        duration=float(t[-1]),
        relative_performance=rel.tolist() if rel is not None else None,
    )


def base_decay(t: np.ndarray, start: float = 0.9, total_loss: float = 0.3) -> np.ndarray:
    """Typical curve: fast early loss, then slow linear decay."""
    dur = t[-1]
    return start - total_loss * (t / dur) + 0.1 * np.exp(-t / (dur * 0.015))


def sigmoid_step(t: np.ndarray, at: float, size: float, width: float) -> np.ndarray:
    return size / (1 + np.exp(np.clip(-(t - at) / width, -50, 50)))


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch):
    """Never pop a browser window from tests."""
    monkeypatch.setenv("VRA_OPEN_REPORTS", "0")
    monkeypatch.setattr("webbrowser.open", lambda *a, **k: True)
