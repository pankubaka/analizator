"""Speech transcription with faster-whisper, word-level timestamps."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel

WHISPER_SAMPLE_RATE = 16000


class Word(BaseModel):
    start: float
    end: float
    word: str
    probability: float | None = None


class Segment(BaseModel):
    start: float
    end: float
    text: str
    words: list[Word]


class Transcript(BaseModel):
    model: str
    device: str
    language: str | None
    language_probability: float | None = None
    segments: list[Segment]

    def text_between(self, start: float, end: float) -> str:
        """Words overlapping [start, end], joined into text."""
        words = [w.word for s in self.segments for w in s.words if w.end > start and w.start < end]
        return "".join(words).strip()


def resolve_device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import ctranslate2

        return "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    except Exception:
        return "cpu"


def resolve_model(model: str, device: str) -> str:
    if model != "auto":
        return model
    return "large-v3" if device == "cuda" else "small"


def build_transcript(segments: Iterable[Any], info: Any, model: str, device: str) -> Transcript:
    """Convert faster-whisper segment objects into our model."""
    out: list[Segment] = []
    for seg in segments:
        words = [
            Word(
                start=round(float(w.start), 3),
                end=round(float(w.end), 3),
                word=w.word,
                probability=round(float(w.probability), 4) if w.probability is not None else None,
            )
            for w in (seg.words or [])
        ]
        out.append(
            Segment(
                start=round(float(seg.start), 3),
                end=round(float(seg.end), 3),
                text=seg.text.strip(),
                words=words,
            )
        )
    return Transcript(
        model=model,
        device=device,
        language=getattr(info, "language", None),
        language_probability=getattr(info, "language_probability", None),
        segments=out,
    )


def decode_audio(video: Path, sample_rate: int = WHISPER_SAMPLE_RATE) -> np.ndarray:
    """Decode the audio track to mono float32 PCM with system ffmpeg.

    faster-whisper's own decoder relies on PyAV and breaks with newer PyAV releases
    (`av.open(..., metadata_errors=...)` was removed), so we feed it a ready array.
    """
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(video), "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-f", "f32le", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def transcribe(
    video: Path, model: str = "auto", device: str = "auto", language: str | None = None
) -> Transcript:
    from faster_whisper import WhisperModel  # heavy import

    dev = resolve_device(device)
    name = resolve_model(model, dev)
    compute_type = "float16" if dev == "cuda" else "int8"
    whisper = WhisperModel(name, device=dev, compute_type=compute_type)
    audio = decode_audio(video)
    segments, info = whisper.transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True
    )
    return build_transcript(segments, info, name, dev)
