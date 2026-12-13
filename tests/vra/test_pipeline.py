"""End-to-end offline pipeline on a generated video (needs ffmpeg)."""

import json

import pytest

from vra.config import Format, Platform, Settings
from vra.media import transcribe as transcribe_mod
from vra.media.transcribe import Segment, Transcript, Word
from vra.pipeline import run_offline

from vra_helpers import requires_ffmpeg
from vra_sample import make_curve, make_video

pytestmark = [pytest.mark.media, requires_ffmpeg]

SECONDS = 12.0


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    video = d / "sample.mp4"
    cuts = make_video(video, SECONDS)
    curve = d / "curve.csv"
    make_curve(curve, SECONDS, drop_at=7.0, drop_pp=12.0)
    return video, curve, cuts


@pytest.fixture
def fake_whisper(monkeypatch):
    """faster-whisper downloads models from the network; replace it with a stub."""
    calls = []

    def fake(video, model="auto", device="auto", language=None):
        calls.append(video)
        return Transcript(
            model="stub",
            device="cpu",
            language="pl",
            segments=[
                Segment(
                    start=0.0, end=1.0, text="Cześć", words=[Word(start=0.0, end=1.0, word="Cześć")]
                )
            ],
        )

    monkeypatch.setattr(transcribe_mod, "transcribe", fake)
    return calls


def test_offline_pipeline_writes_all_artefacts_and_uses_cache(sample, tmp_path, fake_whisper):
    video, curve, cuts = sample
    settings = Settings(VRA_DATA_DIR=tmp_path / "data")
    logs: list[str] = []
    res = run_offline(
        settings,
        video=video,
        curve_file=curve,
        platform=Platform.youtube,
        fmt=Format.reel,
        log=logs.append,
    )
    out = res.dir
    for name in (
        "probe.json",
        "curve.json",
        "events.json",
        "scenes.json",
        "transcript.json",
        "ocr.json",
        "audio.json",
    ):
        assert (out / name).exists(), name
    assert (out / "frames" / "index.json").exists()

    index = json.loads((out / "frames" / "index.json").read_text())
    assert len(index["frames"]) == int(SECONDS / 0.5)
    for f in index["frames"]:
        assert (out / "frames" / f["file"]).exists()
    assert set(index["windows"]) >= {"hook", "ending", "drop_01"}

    events = json.loads((out / "events.json").read_text())
    drop = next(e for e in events["events"] if e["kind"] == "drop")
    assert drop["t_start"] <= 7.0 <= drop["t_end"]

    scenes = json.loads((out / "scenes.json").read_text())
    assert scenes["cuts"] == pytest.approx(cuts, abs=0.1)

    audio = json.loads((out / "audio.json").read_text())
    assert any(
        s["start"] <= 6.5 and s["end"] >= 8.5 for s in audio["silences"]
    )  # silent 3rd segment

    ocr = json.loads((out / "ocr.json").read_text())
    if any("SUBSCRIBE" in s["text"] for s in ocr["spans"]):  # needs a font for drawtext
        span = next(s for s in ocr["spans"] if "SUBSCRIBE" in s["text"])
        assert 3.0 <= span["start"] <= 3.5 and 5.5 <= span["end"] < 6.0

    assert len(fake_whisper) == 1

    # Second run: everything comes from cache, transcription is not repeated.
    logs.clear()
    run_offline(
        settings,
        video=video,
        curve_file=curve,
        platform=Platform.youtube,
        fmt=Format.reel,
        log=logs.append,
    )
    assert len(fake_whisper) == 1
    assert sum("(cache)" in line for line in logs) >= 7


def test_curve_only_without_video(tmp_path, sample):
    _, curve, _ = sample
    settings = Settings(VRA_DATA_DIR=tmp_path / "data")
    res = run_offline(settings, video=None, curve_file=curve, duration=SECONDS, log=lambda _: None)
    assert (res.dir / "events.json").exists()
    assert not (res.dir / "frames").exists()
