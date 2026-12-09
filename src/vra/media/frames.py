"""Frame extraction with ffmpeg: a regular index (every N s) plus dense frames in event windows."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from pydantic import BaseModel

from vra.media.ffmpeg import FFmpegError, ffmpeg

JPEG_QSCALE = "4"  # ffmpeg mjpeg qscale, roughly JPEG quality 80


class Frame(BaseModel):
    t: float
    file: str  # relative to the frames directory


class FrameIndex(BaseModel):
    step_s: float
    long_side_px: int
    frames: list[Frame]
    windows: dict[str, list[Frame]] = {}


def scale_filter(long_side: int) -> str:
    """Scale so the longer side is at most `long_side`, never upscale, keep even dimensions."""
    n = int(long_side)
    return f"scale=w='if(gte(iw,ih),min({n},iw),-2)':h='if(gte(iw,ih),-2,min({n},ih))'"


def frame_name(t: float) -> str:
    return f"f{round(t * 1000):08d}.jpg"


def window_timestamps(start: float, end: float, step: float, max_frames: int) -> list[float]:
    """Evenly spaced timestamps in [start, end], at most `max_frames`, at least `step` apart."""
    if end <= start:
        return [round(start, 3)]
    count = int(np.floor((end - start) / step + 1e-9)) + 1
    count = max(1, min(count, max_frames))
    if count == 1:
        return [round((start + end) / 2, 3)]
    return [round(float(x), 3) for x in np.linspace(start, end, count)]


def index_select_filter(step: float, fps: float) -> str:
    """Select the first frame at or after every multiple of `step` seconds.

    (ffmpeg's fps filter centres its sampling windows, which shifts frames by ~step/2.)
    """
    frame = 1.0 / fps if fps > 0 else 1.0 / 30
    frame = min(frame, step)
    return f"select='lt(mod(t+0.0001\\,{step})\\,{frame:.6f})'"


def extract_index_frames(
    video: Path, root: Path, out_dir: Path, step: float, long_side: int, fps: float
) -> list[Frame]:
    """One ffmpeg pass extracting a frame every `step` seconds; paths relative to `root`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = out_dir / "tmp_%08d.jpg"
    ffmpeg(
        [
            "-i", str(video),
            "-vf", f"{index_select_filter(step, fps)},{scale_filter(long_side)}",
            "-fps_mode", "vfr",
            "-q:v", JPEG_QSCALE,
            "-y", str(pattern),
        ]
    )  # fmt: skip
    produced = sorted(out_dir.glob("tmp_*.jpg"))
    frames: list[Frame] = []
    for i, src in enumerate(produced):
        t = round(i * step, 3)
        dst = out_dir / frame_name(t)
        src.replace(dst)
        frames.append(Frame(t=t, file=dst.relative_to(root).as_posix()))
    return frames


def extract_frames_at(
    video: Path, root: Path, out_dir: Path, timestamps: list[float], long_side: int
) -> list[Frame]:
    """Extract single frames at exact timestamps (accurate input seeking)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Frame] = []
    for t in timestamps:
        dst = out_dir / frame_name(t)
        # The container may outlast the video stream (audio is longer): seeking past the last
        # frame yields nothing, so step back a little before giving up on this timestamp.
        for seek in (t, max(0.0, t - 0.5), max(0.0, t - 2.0)):
            try:
                ffmpeg(
                    [
                        "-ss", f"{seek:.3f}", "-i", str(video),
                        "-frames:v", "1", "-vf", scale_filter(long_side),
                        "-q:v", JPEG_QSCALE, "-y", str(dst),
                    ]
                )  # fmt: skip
                break
            except FFmpegError:
                continue
        if dst.exists():
            frames.append(Frame(t=t, file=dst.relative_to(root).as_posix()))
    return frames
