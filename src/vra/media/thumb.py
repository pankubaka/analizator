"""Small thumbnail per analysis (data/<id>/thumb.jpg) for the report list."""

from __future__ import annotations

import subprocess
from pathlib import Path

THUMB = "thumb.jpg"


def frame_thumbnail(video: Path, dst: Path, duration: float, height: int = 240) -> bool:
    """A frame from ~1 s in (past fade-ins, before most cuts), scaled to `height` px."""
    t = min(1.0, duration * 0.1)
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
        "-vf", f"scale=-2:{height}", "-q:v", "4", str(dst),
    ]  # fmt: skip
    return subprocess.run(cmd, capture_output=True).returncode == 0 and dst.exists()


def download_thumbnail(url: str, dst: Path, client=None) -> bool:
    import httpx

    try:
        resp = (client or httpx).get(url, timeout=15.0)
        resp.raise_for_status()
    except httpx.HTTPError:
        return False
    if not resp.headers.get("content-type", "").startswith("image/"):
        return False
    dst.write_bytes(resp.content)
    return True
