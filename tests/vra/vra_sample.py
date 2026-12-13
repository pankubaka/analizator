"""Synthetic sample material: a short video with known cuts, on-screen text, speech and silence,
plus a matching retention curve with a known drop.

Usage: uv run python tests/vra/vra_sample.py <out_dir> [--seconds 60]
"""

from __future__ import annotations

import argparse
import csv
import shutil
import subprocess
from pathlib import Path

import numpy as np

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial.ttf",
]


def _font() -> str | None:
    return next((f for f in FONT_CANDIDATES if Path(f).exists()), None)


def _has_filter(name: str) -> bool:
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True
    ).stdout
    return any(line.split()[1:2] == [name] for line in out.splitlines() if line.strip())


def make_video(path: Path, seconds: float = 12.0, size: str = "640x360") -> list[float]:
    """Four equal segments with hard cuts. Segment 2 shows big text, segment 3 is silent.

    Returns the cut timestamps.
    """
    seg = seconds / 4
    # Homebrew's default ffmpeg is built without freetype, so drawtext may be missing.
    font = _font() if _has_filter("drawtext") else None
    text = (
        f",drawtext=fontfile='{font}':text='SUBSCRIBE NOW':fontsize=48:fontcolor=white:"
        "x=(w-text_w)/2:y=(h-text_h)/2:box=1:boxcolor=black@0.6"
        if font
        else ""
    )
    sources = [
        f"testsrc2=size={size}:rate=25:duration={seg}",
        f"color=c=0x2050c0:size={size}:rate=25:duration={seg}",
        f"mandelbrot=size={size}:rate=25,trim=duration={seg},setpts=PTS-STARTPTS",
        f"smptebars=size={size}:rate=25:duration={seg}",
    ]
    has_flite = _has_filter("flite")
    speech = (
        f"flite=text='Hello and welcome. Today we look at retention.':voice=slt,"
        f"aresample=44100,apad,atrim=duration={seg}"
        if has_flite
        else f"sine=frequency=440:sample_rate=44100:duration={seg}"
    )
    audio = [
        speech,
        f"sine=frequency=330:sample_rate=44100:duration={seg}",
        f"anullsrc=r=44100:cl=mono,atrim=duration={seg}",
        f"sine=frequency=550:sample_rate=44100:duration={seg}",
    ]
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for s in sources:
        args += ["-f", "lavfi", "-i", s]
    for a in audio:
        args += ["-f", "lavfi", "-i", a]
    graph = (
        f"[1:v]format=yuv420p{text}[v1];"
        "[0:v]format=yuv420p[v0];[2:v]format=yuv420p[v2];[3:v]format=yuv420p[v3];"
        "[4:a]aformat=channel_layouts=mono[a0];[5:a]aformat=channel_layouts=mono[a1];"
        "[6:a]aformat=channel_layouts=mono[a2];[7:a]aformat=channel_layouts=mono[a3];"
        "[v0][a0][v1][a1][v2][a2][v3][a3]concat=n=4:v=1:a=1[v][a]"
    )
    args += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]  # fmt: skip
    subprocess.run(args, check=True)
    return [seg, 2 * seg, 3 * seg]


def make_curve(
    path: Path, seconds: float, drop_at: float, drop_pp: float = 10.0, seed: int = 0
) -> None:
    """YouTube-like curve: 100 points over relative positions, with a sigmoid drop at `drop_at`."""
    rng = np.random.default_rng(seed)
    ratio = np.linspace(0, 1, 101)
    t = ratio * seconds
    r = 0.95 - 0.25 * ratio + 0.05 * np.exp(-t / (seconds * 0.03))
    r -= (drop_pp / 100) / (1 + np.exp(-(t - drop_at) / max(seconds * 0.005, 0.1)))
    r += rng.normal(0, 0.003, len(t))
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["elapsedVideoTimeRatio", "audienceWatchRatio"])
        for a, b in zip(ratio, r, strict=True):
            w.writerow([f"{a:.2f}", f"{b:.4f}"])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out_dir", type=Path)
    p.add_argument("--seconds", type=float, default=60.0)
    a = p.parse_args()
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg not found")
    a.out_dir.mkdir(parents=True, exist_ok=True)
    video = a.out_dir / "sample.mp4"
    cuts = make_video(video, a.seconds)
    make_curve(a.out_dir / "sample_curve.csv", a.seconds, drop_at=cuts[1] + a.seconds / 8)
    print(f"{video} (cuts at {cuts})")
    print(a.out_dir / "sample_curve.csv")


if __name__ == "__main__":
    main()
