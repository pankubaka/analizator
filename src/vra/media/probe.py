"""Video metadata via ffprobe: duration, fps, resolution, orientation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from vra.media.ffmpeg import ffprobe


class MediaInfo(BaseModel):
    path: str
    duration: float
    fps: float
    width: int  # display width (rotation applied)
    height: int  # display height (rotation applied)
    orientation: Literal["horizontal", "vertical", "square"]
    has_audio: bool
    video_codec: str | None = None
    audio_codec: str | None = None

    @property
    def vertical(self) -> bool:
        return self.orientation == "vertical"


def _parse_rate(rate: str | None) -> float:
    if not rate or rate in ("0/0", "0"):
        return 0.0
    if "/" in rate:
        num, den = rate.split("/", 1)
        return float(num) / float(den) if float(den) else 0.0
    return float(rate)


def _rotation(stream: dict) -> int:
    rot = stream.get("tags", {}).get("rotate")
    if rot is not None:
        return int(float(rot)) % 360
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(float(sd["rotation"])) % 360
    return 0


def parse_probe(data: dict, path: str = "") -> MediaInfo:
    """Build MediaInfo from `ffprobe -show_format -show_streams -of json` output."""
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise ValueError(f"no video stream in {path}")

    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0.0)
    fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))
    w, h = int(video["width"]), int(video["height"])
    if _rotation(video) in (90, 270):
        w, h = h, w
    orientation = "square" if w == h else ("vertical" if h > w else "horizontal")
    return MediaInfo(
        path=path,
        duration=duration,
        fps=round(fps, 4),
        width=w,
        height=h,
        orientation=orientation,
        has_audio=audio is not None,
        video_codec=video.get("codec_name"),
        audio_codec=audio.get("codec_name") if audio else None,
    )


def probe(path: Path) -> MediaInfo:
    proc = ffprobe(["-show_format", "-show_streams", "-of", "json", str(path)])
    return parse_probe(json.loads(proc.stdout), str(path))
