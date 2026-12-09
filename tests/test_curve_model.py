import json

import pytest

from vra.curve.model import RetentionCurve, load_curve_file


def test_json_parallel_arrays(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"t": [0, 10, 20], "retention": [1.0, 0.8, 0.7], "duration": 20}))
    c = load_curve_file(p)
    assert c.t == [0, 10, 20]
    assert c.retention == [1.0, 0.8, 0.7]
    assert c.duration == 20


def test_json_points_in_percent(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"time": 0, "retention": 100}, {"time": 5, "retention": 60}]))
    c = load_curve_file(p)
    assert c.retention == pytest.approx([1.0, 0.6])
    assert c.duration == 5


def test_csv_youtube_ratio_needs_duration(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text(
        "elapsedVideoTimeRatio,audienceWatchRatio,relativeRetentionPerformance\n"
        "0.0,1.2,0.5\n0.5,0.6,0.4\n1.0,0.3,0.3\n"
    )
    with pytest.raises(ValueError, match="duration"):
        load_curve_file(p)
    c = load_curve_file(p, duration=200)
    assert c.t == [0, 100, 200]
    assert c.retention[0] == pytest.approx(1.2)  # rewatch ratio > 1 is kept
    assert c.relative_performance == [0.5, 0.4, 0.3]


def test_csv_unsorted_is_sorted(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("t,retention\n10,0.5\n0,1\n5,0.7\n")
    c = load_curve_file(p)
    assert c.t == [0, 5, 10]
    assert c.retention == [1, 0.7, 0.5]


def test_missing_columns(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("foo,bar\n1,2\n3,4\n")
    with pytest.raises(ValueError, match="retention"):
        load_curve_file(p)


def test_resample_grid():
    c = RetentionCurve(t=[0, 10], retention=[1.0, 0.0], duration=10)
    r = c.resample(2.5)
    assert r.t == [0, 2.5, 5, 7.5, 10]
    assert r.retention == pytest.approx([1, 0.75, 0.5, 0.25, 0])


def test_validation():
    with pytest.raises(ValueError):
        RetentionCurve(t=[0, 1], retention=[1.0], duration=1)
    with pytest.raises(ValueError):
        RetentionCurve(t=[1, 0], retention=[1.0, 0.5], duration=1)


def test_csv_youtube_studio_export_pl(tmp_path):
    p = tmp_path / "Wszystkie.csv"
    p.write_text(
        "﻿Pozycja filmu (%),Bezwzględny wskaźnik utrzymania uwagi odbiorców (%)\n"
        "0,92.35\n1,76.35\n50,40\n99,20.5\n",
        encoding="utf-8",
    )
    c = load_curve_file(p, duration=200)
    assert c.t == pytest.approx([0, 2, 100, 198])
    assert c.retention == pytest.approx([0.9235, 0.7635, 0.40, 0.205])
