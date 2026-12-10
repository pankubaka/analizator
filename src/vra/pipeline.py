"""Offline analysis pipeline (Etap 1): curve + media index -> artefacts in data/<analysis_id>/.

Every step writes one file and is skipped when that file already exists, unless forced.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from vra.config import PROFILES, Format, Platform, Settings, resolve_format
from vra.curve.detect import Detection, curve_payload, detect_events
from vra.curve.model import RetentionCurve, load_curve_file
from vra.media.frames import FrameIndex, extract_frames_at, extract_index_frames, window_timestamps
from vra.media.probe import MediaInfo, probe

M = TypeVar("M", bound=BaseModel)
Log = Callable[[str], None]

STEPS = ("frames", "scenes", "transcript", "ocr", "audio")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", text).strip("-").lower()
    return slug or "analysis"


def write_json(path: Path, data: BaseModel | dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def cached[M: BaseModel](path: Path, model: type[M], compute: Callable[[], M], force: bool, log: Log) -> M:
    if path.exists() and not force:
        log(f"  ↺ {path.name} (cache)")
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    result = compute()
    write_json(path, result)
    log(f"  ✓ {path.name}")
    return result


class AnalysisManifest(BaseModel):
    id: str
    platform: Platform
    format: Format
    file: str | None
    curve_source: str | None
    duration: float
    created_at: str
    steps_skipped: list[str] = []
    title: str | None = None
    external_id: str | None = None
    published_at: str | None = None
    profile: str | None = None
    metrics: dict[str, float] = {}  # platform aggregates (views, avg watch time…)


class OfflineResult(BaseModel):
    dir: Path
    manifest: AnalysisManifest
    media: MediaInfo | None
    detection: Detection | None


def run_offline(
    settings: Settings,
    *,
    video: Path | None,
    curve_file: Path | None,
    curve: RetentionCurve | None = None,
    platform: Platform = Platform.other,
    fmt: Format | None = None,
    analysis_id: str | None = None,
    duration: float | None = None,
    force: bool = False,
    skip: set[str] | None = None,
    title: str | None = None,
    external_id: str | None = None,
    published_at: str | None = None,
    profile_name: str | None = None,
    metrics: dict[str, float] | None = None,
    log: Log = print,
) -> OfflineResult:
    if video is None and curve_file is None and curve is None:
        raise ValueError("Podaj --file i/lub --curve-file.")
    skip = set(skip or ())
    source = video or curve_file
    base_name = external_id or (source.stem if source else "analysis")
    aid = analysis_id or slugify(base_name)
    out = settings.analysis_dir(aid)
    out.mkdir(parents=True, exist_ok=True)
    log(f"Analiza `{aid}` → {out}")

    media: MediaInfo | None = None
    if video is not None:
        if not video.exists():
            raise FileNotFoundError(video)
        media = cached(out / "probe.json", MediaInfo, lambda: probe(video), force, log)
        duration = media.duration

    if curve_file is not None:
        curve = load_curve_file(curve_file, duration=duration)
    if curve is not None:
        if duration is None:
            duration = curve.duration
        elif abs(curve.duration - duration) > 1e-6:
            curve = curve.model_copy(update={"duration": duration})
    assert duration is not None

    fmt = fmt or resolve_format(platform, duration, media.vertical if media else None)
    profile = PROFILES[fmt]
    log(f"  format: {fmt.value}, długość: {duration:.1f} s")

    detection: Detection | None = None
    if curve is not None:
        curve_path = out / "curve.json"
        if force or not curve_path.exists():
            write_json(curve_path, curve_payload(curve, fmt, profile))
            log("  ✓ curve.json")
        else:
            log("  ↺ curve.json (cache)")
        detection = cached(
            out / "events.json", Detection, lambda: detect_events(curve, fmt, profile), force, log
        )

    if media is not None:
        frames_dir = out / "frames"
        index: FrameIndex | None = None
        if "frames" not in skip:

            def event_windows(events: list) -> dict[str, list]:
                windows = {}
                last = max(0.0, media.duration - 0.05)  # no frame exists exactly at the end
                for event in events:
                    ts = window_timestamps(
                        min(event.window_start, last),
                        min(event.window_end, last),
                        profile.event_frame_step_s,
                        profile.max_frames_per_window,
                    )
                    windows[event.id] = extract_frames_at(
                        video, frames_dir, frames_dir / "windows" / event.id, ts, profile.frame_long_side_px
                    )
                return windows

            def make_frames() -> FrameIndex:
                frames = extract_index_frames(
                    video,
                    frames_dir,
                    frames_dir / "index",
                    profile.index_frame_step_s,
                    profile.frame_long_side_px,
                    media.fps,
                )
                return FrameIndex(
                    step_s=profile.index_frame_step_s,
                    long_side_px=profile.frame_long_side_px,
                    frames=frames,
                    windows=event_windows(detection.events if detection else []),
                )

            index = cached(frames_dir / "index.json", FrameIndex, make_frames, force, log)
            # The index may have been cached before a curve was known: add missing event windows.
            missing = [e for e in (detection.events if detection else []) if e.id not in index.windows]
            if missing:
                index.windows.update(event_windows(missing))
                write_json(frames_dir / "index.json", index)
                log(f"  ✓ frames/windows ({len(missing)} okien zdarzeń)")

        if "scenes" not in skip:
            from vra.media.scenes import Scenes, detect_scenes

            cached(out / "scenes.json", Scenes, lambda: detect_scenes(video, media.duration), force, log)

        if "audio" not in skip and media.has_audio:
            from vra.media.audio import AudioAnalysis, analyze_audio

            cached(out / "audio.json", AudioAnalysis, lambda: analyze_audio(video), force, log)

        if "transcript" not in skip and media.has_audio:
            from vra.media.transcribe import Transcript, transcribe

            cached(
                out / "transcript.json",
                Transcript,
                lambda: transcribe(
                    video, settings.whisper_model, settings.whisper_device, settings.whisper_language
                ),
                force,
                log,
            )

        if "ocr" not in skip and index is not None:
            from vra.media.ocr import OcrResult, run_ocr

            cached(
                out / "ocr.json",
                OcrResult,
                lambda: run_ocr(index.frames, frames_dir, index.step_s, settings.ocr_stride),
                force,
                log,
            )

    # Metadata given on an earlier run (e.g. --title) survives re-runs without it.
    prev: dict = {}
    if (out / "analysis.json").exists():
        prev = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
    title = title or prev.get("title")
    external_id = external_id or prev.get("external_id")
    published_at = published_at or prev.get("published_at")
    profile_name = profile_name or prev.get("profile")
    metrics = metrics or prev.get("metrics") or {}

    manifest = AnalysisManifest(
        id=aid,
        platform=platform,
        format=fmt,
        file=str(video) if video else None,
        curve_source=curve.source if curve else None,
        duration=duration,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        steps_skipped=sorted(skip),
        title=title,
        external_id=external_id,
        published_at=published_at,
        profile=profile_name,
        metrics=metrics,
    )
    write_json(out / "analysis.json", manifest)
    return OfflineResult(dir=out, manifest=manifest, media=media, detection=detection)
