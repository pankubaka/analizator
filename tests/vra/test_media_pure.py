"""Media helpers that don't need ffmpeg."""

from types import SimpleNamespace

import numpy as np
import pytest

from vra.media.audio import analyze_samples
from vra.media.frames import Frame, frame_name, window_timestamps
from vra.media.ocr import parse_rapidocr, run_ocr
from vra.media.probe import parse_probe
from vra.media.scenes import shot_stats, shots_from_cuts
from vra.media.transcribe import build_transcript, resolve_model

SR = 16_000


def tone(seconds, amp=0.5, freq=440):
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_audio_silence_and_jumps():
    samples = np.concatenate([tone(2), np.zeros(2 * SR, np.float32), tone(2, amp=0.05)])
    a = analyze_samples(samples, SR, window_s=0.5)
    assert len(a.t) == 12
    assert a.rms_db[0] == pytest.approx(20 * np.log10(0.5 / np.sqrt(2)), abs=0.1)
    assert [(s.start, s.end) for s in a.silences] == [(2.0, 4.0)]
    jump_times = [j.t for j in a.jumps]
    assert 2.0 in jump_times and 4.0 in jump_times


def test_audio_empty():
    a = analyze_samples(np.zeros(0, np.float32), SR)
    assert a.t == [] and a.silences == [] and a.jumps == []


def test_shot_stats_window():
    cuts = [2.0, 4.0, 10.0]
    s = shot_stats(cuts, 0.0, 12.0)
    assert (s.cuts, s.shots, s.mean_shot_s, s.longest_shot_s) == (3, 4, 3.0, 6.0)
    w = shot_stats(cuts, 3.0, 9.0)
    assert (w.cuts, w.longest_shot_s) == (1, 5.0)
    shots = shots_from_cuts(cuts, 12.0)
    assert [(x.start, x.end) for x in shots] == [(0, 2), (2, 4), (4, 10), (10, 12)]


def test_window_timestamps():
    assert window_timestamps(10, 12, 0.5, 10) == [10, 10.5, 11, 11.5, 12]
    ts = window_timestamps(0, 30, 0.5, 10)
    assert len(ts) == 10 and ts[0] == 0 and ts[-1] == 30
    assert window_timestamps(5, 5, 0.5, 10) == [5]
    assert frame_name(12.5) == "f00012500.jpg"


def test_parse_probe_rotation_and_rate():
    data = {
        "format": {"duration": "31.5"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
             "avg_frame_rate": "30000/1001", "side_data_list": [{"rotation": -90}]},
            {"codec_type": "audio", "codec_name": "aac"},
        ],
    }  # fmt: skip
    info = parse_probe(data, "x.mp4")
    assert (info.width, info.height, info.orientation) == (1080, 1920, "vertical")
    assert info.fps == pytest.approx(29.97, abs=0.01)
    assert info.duration == 31.5 and info.has_audio


def test_transcript_from_whisper_objects():
    w = lambda s, e, txt: SimpleNamespace(start=s, end=e, word=txt, probability=0.9)  # noqa: E731
    words = [w(0.0, 0.8, " Cześć"), w(0.9, 2.0, " wszystkim")]
    segs = [
        SimpleNamespace(start=0.0, end=2.0, text=" Cześć wszystkim", words=words),
        SimpleNamespace(start=5.0, end=6.0, text=" dzisiaj", words=[w(5.0, 6.0, " dzisiaj")]),
    ]
    tr = build_transcript(
        segs, SimpleNamespace(language="pl", language_probability=0.98), "small", "cpu"
    )
    assert tr.language == "pl"
    assert tr.segments[0].text == "Cześć wszystkim"
    assert tr.text_between(0.5, 1.0) == "Cześć wszystkim"
    assert tr.text_between(3.0, 4.0) == ""
    assert resolve_model("auto", "cuda") == "large-v3"
    assert resolve_model("auto", "cpu") == "small"
    assert resolve_model("medium", "cpu") == "medium"


def test_ocr_spans_with_fake_engine(tmp_path):
    box = [[0, 0], [1, 0], [1, 1], [0, 1]]
    texts = {
        0.0: None,
        1.0: [[box, "SUBSKRYBUJ", 0.95]],
        2.0: [[box, "SUBSKRYBUJ", 0.9]],
        3.0: [[box, "x", 0.2]],
    }
    frames = [Frame(t=t, file=f"index/{frame_name(t)}") for t in texts]
    by_file = {str(tmp_path / f.file): texts[f.t] for f in frames}
    res = run_ocr(frames, tmp_path, step=1.0, engine=lambda p: by_file[p])
    assert [f.t for f in res.frames] == [1.0, 2.0]  # low score line dropped
    assert [(s.start, s.end, s.text) for s in res.spans] == [(1.0, 2.0, "SUBSKRYBUJ")]
    assert res.text_between(0, 1.5) == ["SUBSKRYBUJ"]
    assert parse_rapidocr(None) == []
