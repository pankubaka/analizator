"""Thin subprocess wrappers around the system ffmpeg / ffprobe binaries."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence


class FFmpegError(RuntimeError):
    pass


def require(binary: str) -> str:
    path = shutil.which(binary)
    if path is None:
        raise FFmpegError(
            f"`{binary}` not found on PATH. Install ffmpeg (e.g. `brew install ffmpeg`)."
        )
    return path


def run(
    binary: str, args: Sequence[str], *, capture_bytes: bool = False
) -> subprocess.CompletedProcess:
    cmd = [require(binary), *args]
    proc = subprocess.run(cmd, capture_output=True, text=not capture_bytes, check=False)
    if proc.returncode != 0:
        err = proc.stderr if isinstance(proc.stderr, str) else proc.stderr.decode(errors="replace")
        raise FFmpegError(f"{binary} failed ({proc.returncode}): {err.strip()[-2000:]}")
    return proc


def ffmpeg(args: Sequence[str], *, capture_bytes: bool = False) -> subprocess.CompletedProcess:
    return run(
        "ffmpeg",
        ["-hide_banner", "-loglevel", "error", "-nostdin", *args],
        capture_bytes=capture_bytes,
    )


def ffprobe(args: Sequence[str]) -> subprocess.CompletedProcess:
    return run("ffprobe", ["-hide_banner", "-loglevel", "error", *args])
