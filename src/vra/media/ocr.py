"""On-screen text via RapidOCR (offline, ONNX) on index frames."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from vra.media.frames import Frame

MIN_SCORE = 0.5


class TextLine(BaseModel):
    text: str
    score: float
    box: list[list[float]]


class FrameText(BaseModel):
    t: float
    file: str
    lines: list[TextLine]

    @property
    def text(self) -> str:
        return " | ".join(line.text for line in self.lines)


class TextSpan(BaseModel):
    """Consecutive frames showing the same text."""

    start: float
    end: float
    text: str


class OcrResult(BaseModel):
    engine: str
    frames: list[FrameText]  # only frames with detected text
    spans: list[TextSpan]

    def text_between(self, start: float, end: float) -> list[str]:
        return [s.text for s in self.spans if s.end >= start and s.start <= end]


def parse_rapidocr(result: Any, min_score: float = MIN_SCORE) -> list[TextLine]:
    """RapidOCR returns a list of [box, text, score] or None."""
    lines: list[TextLine] = []
    for box, text, score in result or []:
        if float(score) >= min_score and str(text).strip():
            lines.append(
                TextLine(
                    text=str(text).strip(),
                    score=round(float(score), 4),
                    box=[[float(x), float(y)] for x, y in box],
                )
            )
    return lines


def build_spans(frames: list[FrameText], step: float) -> list[TextSpan]:
    spans: list[TextSpan] = []
    for f in frames:
        text = f.text
        if spans and spans[-1].text == text and f.t - spans[-1].end <= step * 1.5:
            spans[-1].end = f.t
        else:
            spans.append(TextSpan(start=f.t, end=f.t, text=text))
    return spans


def run_ocr(
    frames: list[Frame],
    root: Path,
    step: float,
    stride: int = 1,
    engine: Callable[[str], Any] | None = None,
) -> OcrResult:
    """OCR every `stride`-th frame. `engine(path) -> rapidocr result` can be injected for tests."""
    if engine is None:
        from rapidocr_onnxruntime import RapidOCR  # heavy import

        ocr = RapidOCR()

        def engine(path: str) -> Any:
            result, _elapsed = ocr(path)
            return result

    found: list[FrameText] = []
    for frame in frames[::stride]:
        lines = parse_rapidocr(engine(str(root / frame.file)))
        if lines:
            found.append(FrameText(t=frame.t, file=frame.file, lines=lines))
    return OcrResult(
        engine="rapidocr-onnxruntime", frames=found, spans=build_spans(found, step * stride)
    )
