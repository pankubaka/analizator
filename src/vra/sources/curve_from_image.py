"""Retention curve read from a screenshot (Instagram / TikTok app) by Claude vision, plus sanity checks.

`read_curve_image` is the only function that calls the model; checks and conversion are pure.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from vra.analysis import llm
from vra.curve.model import RetentionCurve

MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

# Sanity thresholds
START_RANGE = (0.8, 1.2)  # Instagram / TikTok curves start at ~100%
MAX_RISE_PP = 3.0  # rises above this are reported (rewatches are possible, but rare and small)
AVG_TOLERANCE = 0.25  # relative difference to the reported average watch time
MIN_POINTS = 10


class CurvePoint(BaseModel):
    position: float = Field(description="Położenie na osi X od 0 (lewa krawędź wykresu) do 1 (prawa).")
    retention_pct: float = Field(description="Wartość krzywej w procentach widzów.")


class PlotBox(BaseModel):
    """Plot area as fractions of the image size; top = y_axis_max_pct line, bottom = 0% line."""

    left: float
    top: float
    right: float
    bottom: float


class CurveReading(BaseModel):
    duration_s: float | None = Field(
        description="Długość rolki w sekundach z etykiety końca osi X, jeśli jest widoczna; inaczej null."
    )
    y_axis_max_pct: float = Field(description="Wartość procentowa górnej krawędzi obszaru wykresu.")
    plot_box: PlotBox = Field(
        description="Obszar wykresu jako ułamki szerokości i wysokości obrazu (0–1): left/right to "
        "początek i koniec osi X, top to linia y_axis_max_pct, bottom to linia 0%."
    )
    points: list[CurvePoint] = Field(description="Co najmniej 40 punktów równo rozłożonych wzdłuż osi X.")
    avg_watch_time_s: float | None = Field(
        description="Średni czas oglądania w sekundach, jeśli jest na screenshocie; inaczej null."
    )
    notes: str = Field(description="Krótko: co utrudniało odczyt, albo pusty tekst.")


class CurveCheck(BaseModel):
    ok: bool
    warnings: list[str]
    start_pct: float
    est_avg_watch_s: float | None = None
    reported_avg_watch_s: float | None = None


SYSTEM = """\
Odczytujesz wykres utrzymania uwagi (retencji) widzów ze screenshota aplikacji, \
zwykle Instagrama albo TikToka. Zwracasz dokładne wartości liczbowe linii wykresu, \
bez interpretacji. Odpowiadasz po polsku."""

TASK = """\
Odczytaj krzywą retencji z tego screenshota.
- Ustal obszar wykresu: lewa i prawa krawędź osi X (początek i koniec rolki), linia 0% i górna \
linia skali. Podaj go jako ułamki szerokości i wysokości całego obrazu.
- Jeśli oś Y nie ma podpisów, przyjmij, że górna krawędź obszaru to 100%, a krzywa zaczyna się \
w okolicy 100%.
- Prześledź linię dokładnie i podaj co najmniej 40 punktów równo rozłożonych od pozycji 0 do 1, \
łącznie z pierwszym i ostatnim punktem. Nie wygładzaj: zachowaj załamania i lokalne wzrosty.
- Jeśli widać długość rolki (etykieta końca osi X) albo średni czas oglądania, przepisz je \
w sekundach; w przeciwnym razie zwróć null."""


def image_block(path: Path) -> dict:
    media = MEDIA_TYPES.get(path.suffix.lower())
    if media is None:
        raise ValueError(f"Nieobsługiwany format obrazu: {path.suffix} (PNG, JPG, WEBP, HEIC)")
    data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}


def read_curve_image(
    client: Any, image: Path, *, model: str, effort: str = "high"
) -> tuple[CurveReading, llm.Usage]:
    content = [image_block(image), {"type": "text", "text": TASK}]
    res = llm.call_structured(
        client, model=model, system=SYSTEM, content=content, schema=CurveReading, effort=effort
    )
    if res.parsed is None:
        raise llm.LLMError(f"Nie udało się odczytać krzywej ze screenshota: {res.warning}")
    return res.parsed, res.usage


def reading_to_curve(reading: CurveReading, duration: float, source: str) -> RetentionCurve:
    pts = sorted((min(max(p.position, 0.0), 1.0), p.retention_pct) for p in reading.points)
    # Collapse duplicate positions (keep the mean) so time is strictly increasing.
    pos: list[float] = []
    ret: list[float] = []
    for x, y in pts:
        if pos and abs(x - pos[-1]) < 1e-6:
            ret[-1] = (ret[-1] + y) / 2
        else:
            pos.append(x)
            ret.append(y)
    return RetentionCurve(
        t=[x * duration for x in pos],
        retention=[y / 100.0 for y in ret],
        duration=duration,
        source=source,
    )


def parse_watch_time(value: str | float | None) -> float | None:
    """'12.4', '0:12', '1:05' -> seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return float(value)
    text = value.strip().lower().rstrip("s").replace(",", ".")
    if ":" in text:
        m, s = text.split(":", 1)
        return int(m) * 60 + float(s)
    return float(text)


def check_curve(curve: RetentionCurve, reported_avg_s: float | None = None) -> CurveCheck:
    warnings: list[str] = []
    r = curve.r_array
    t = curve.t_array
    start = float(r[0])
    if len(r) < MIN_POINTS:
        warnings.append(f"Za mało punktów ({len(r)}), odczyt może być niedokładny.")
    if not START_RANGE[0] <= start <= START_RANGE[1]:
        warnings.append(f"Krzywa zaczyna się od {start * 100:.0f}%, a powinna od około 100%.")
    rises = np.diff(r) * 100
    big = [(float(t[i + 1]), float(d)) for i, d in enumerate(rises) if d > MAX_RISE_PP]
    if big:
        where = ", ".join(f"{x:.1f} s (+{d:.1f} p.p.)" for x, d in big[:3])
        warnings.append(f"Krzywa rośnie w {len(big)} miejscach ({where}): sprawdź, czy to nie błąd odczytu.")
    # Average watch time ≈ area under the retention curve (fraction × seconds).
    est = float(np.trapezoid(r, t)) if len(r) > 1 else None
    if reported_avg_s and est:
        diff = abs(est - reported_avg_s) / reported_avg_s
        if diff > AVG_TOLERANCE:
            warnings.append(
                f"Pole pod krzywą daje średni czas {est:.1f} s, a platforma podaje {reported_avg_s:.1f} s "
                f"(różnica {diff:.0%})."
            )
    return CurveCheck(
        ok=not warnings,
        warnings=warnings,
        start_pct=round(start * 100, 1),
        est_avg_watch_s=round(est, 2) if est is not None else None,
        reported_avg_watch_s=reported_avg_s,
    )


class ImageCurveRecord(BaseModel):
    """data/<id>/curve_image.json: what was read, from which file, and how it was checked."""

    image: str  # copied screenshot, relative to the analysis directory
    model: str
    reading: CurveReading
    check: CurveCheck
    usage: llm.Usage


HEIF_SUFFIXES = {".heic", ".heif"}


def convert_heif(src: Path, dst: Path) -> None:
    """iPhone screenshots are HEIC; the model needs PNG/JPEG. sips on macOS, ffmpeg elsewhere."""
    if shutil.which("sips"):
        cmd = ["sips", "-s", "format", "png", str(src), "--out", str(dst)]
    else:
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-frames:v", "1", str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dst.exists():
        raise ValueError(f"Nie udało się przekonwertować {src.name} do PNG: {proc.stderr.strip()}")


def store_image(src: Path, out: Path) -> str:
    """Copy the screenshot next to the analysis (HEIC converted to PNG); returns the file name."""
    out.mkdir(parents=True, exist_ok=True)
    suffix = src.suffix.lower()
    if suffix in HEIF_SUFFIXES:
        name = "curve_source.png"
        convert_heif(src, out / name)
        return name
    name = f"curve_source{suffix}"
    if src.resolve() != (out / name).resolve():
        shutil.copyfile(src, out / name)
    return name


def overlay_points(reading: CurveReading) -> str:
    """SVG polyline points in image fractions (viewBox 0 0 1 1) for visual verification."""
    b = reading.plot_box
    ymax = reading.y_axis_max_pct or 100.0
    pts = []
    for p in sorted(reading.points, key=lambda p: p.position):
        x = b.left + p.position * (b.right - b.left)
        y = b.bottom - (p.retention_pct / ymax) * (b.bottom - b.top)
        pts.append(f"{x:.4f},{y:.4f}")
    return " ".join(pts)


# Videos downloaded from Instagram/TikTok carry a few seconds of platform outro (dimmed frame + logo)
# that the retention chart does not cover. Detect it by comparing with the chart's x-axis length.
OUTRO_MIN_S = 1.0
OUTRO_MIN_RATIO = 0.15


def has_extra_tail(video_s: float, chart_s: float | None) -> bool:
    return bool(chart_s) and video_s - chart_s > max(OUTRO_MIN_S, OUTRO_MIN_RATIO * chart_s)


def parse_yavg(text: str) -> list[tuple[float, float]]:
    """ffmpeg `metadata=print` output -> [(t, mean luma)]."""
    out: list[tuple[float, float]] = []
    t: float | None = None
    for line in text.splitlines():
        if "pts_time:" in line:
            t = float(line.rsplit("pts_time:", 1)[1].split()[0])
        elif "lavfi.signalstats.YAVG=" in line and t is not None:
            out.append((t, float(line.split("=", 1)[1])))
    return out


def find_outro_start(samples: list[tuple[float, float]], near: float, window: float = 1.5) -> float | None:
    """Time of the sharpest brightness drop (≥30%) within ±window s of `near`, else None."""
    best: tuple[float, float] | None = None
    for (_, y0), (t1, y1) in pairwise(samples):
        if abs(t1 - near) > window or y0 <= 0:
            continue
        ratio = y1 / y0
        if ratio < 0.7 and (best is None or ratio < best[1]):
            best = (t1, ratio)
    return round(best[0], 2) if best else None


def luma_samples(video: Path, start: float, end: float, fps: int = 10) -> list[tuple[float, float]]:
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{max(start, 0):.2f}", "-to", f"{end:.2f}", "-i", str(video),
        "-vf", f"fps={fps},scale=160:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
        "-an", "-f", "null", "-",
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, text=True)
    samples = parse_yavg(proc.stdout)
    return [(t + max(start, 0), y) for t, y in samples]


def trim_video(src: Path, end: float, dst: Path) -> None:
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-i", str(src), "-t", f"{end:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", str(dst),
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ValueError(f"Nie udało się przyciąć {src.name}: {proc.stderr.strip()}")
