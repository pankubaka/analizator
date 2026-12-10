"""Stage 3 without network: screenshot curve reading/checks, Facebook and Instagram parsing."""

import json
import shutil
import subprocess
import sys
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from typer.testing import CliRunner

from vra.sources import curve_from_image as cfi
from vra.sources import facebook as fb
from vra.sources import instagram as ig
from vra.sources.meta import MetaAPIError, graph_get


def make_reading(values, duration=None, avg=None):
    n = len(values) - 1
    return cfi.CurveReading(
        duration_s=duration,
        y_axis_max_pct=100,
        plot_box=cfi.PlotBox(left=0.1, top=0.2, right=0.9, bottom=0.6),
        points=[cfi.CurvePoint(position=i / n, retention_pct=v) for i, v in enumerate(values)],
        avg_watch_time_s=avg,
        notes="",
    )


def decay(n=41):
    x = np.linspace(0, 1, n)
    return (100 * (0.35 + 0.65 * np.exp(-4 * x))).round(1).tolist()


def test_reading_to_curve_and_good_check():
    reading = make_reading(decay())
    curve = cfi.reading_to_curve(reading, 20.0, "image:x.png")
    assert curve.t[0] == 0 and curve.t[-1] == 20.0
    assert curve.retention[0] == pytest.approx(1.0)
    area = float(np.trapezoid(curve.r_array, curve.t_array))
    check = cfi.check_curve(curve, reported_avg_s=area * 1.1)
    assert check.ok, check.warnings
    assert check.start_pct == 100.0


def test_check_flags_bad_start_rises_and_avg_mismatch():
    values = decay()
    values[0] = 60.0
    values[20] = values[19] + 10
    curve = cfi.reading_to_curve(make_reading(values), 20.0, "s")
    check = cfi.check_curve(curve, reported_avg_s=30.0)
    text = " ".join(check.warnings)
    assert not check.ok
    assert "60%" in text and "rośnie" in text and "platforma podaje 30.0 s" in text


def test_duplicate_positions_are_merged():
    reading = make_reading([100, 80, 60])
    reading.points.append(cfi.CurvePoint(position=0.5, retention_pct=70))
    curve = cfi.reading_to_curve(reading, 10.0, "s")
    assert curve.t == [0.0, 5.0, 10.0]
    assert curve.retention[1] == pytest.approx(0.75)


def test_parse_watch_time():
    assert cfi.parse_watch_time("12,4 s") == pytest.approx(12.4)
    assert cfi.parse_watch_time("1:05") == 65
    assert cfi.parse_watch_time(None) is None


def test_overlay_maps_plot_box():
    pts = cfi.overlay_points(make_reading([100, 50, 0])).split()
    assert pts[0] == "0.1000,0.2000"  # 100% at the top-left of the plot box
    assert pts[1] == "0.5000,0.4000"
    assert pts[2] == "0.9000,0.6000"  # 0% at the bottom-right


def test_read_curve_image_with_fake_client(tmp_path):
    img = tmp_path / "ig.png"
    img.write_bytes(b"\x89PNG fake")
    calls = []

    def parse(**kw):
        calls.append(kw)
        r = make_reading(decay(), duration=20)
        return SimpleNamespace(
            parsed_output=r,
            content=[SimpleNamespace(type="text", text=r.model_dump_json())],
            usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            stop_reason="end_turn",
            model="m",
        )

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    reading, _ = cfi.read_curve_image(client, img, model="m")
    assert reading.duration_s == 20
    block = calls[0]["messages"][0]["content"][0]
    assert block["type"] == "image" and block["source"]["media_type"] == "image/png"
    with pytest.raises(ValueError):
        cfi.image_block(tmp_path / "x.gif")


def test_facebook_parsing():
    meta = fb.parse_video({"length": 30.5, "description": "Rolka o Switchu\nwięcej"}, "123")
    assert meta.title == "Rolka o Switchu" and meta.duration_s == 30.5
    resp = {
        "data": [
            {"name": "post_video_retention_graph", "values": [{"value": {"0": 1.0, "2": 0.5, "1": 0.7}}]}
        ]
    }
    curve = fb.parse_retention(resp, 30.0, "123")
    assert curve.t == [0.0, 15.0, 30.0]
    assert curve.retention == [1.0, 0.7, 0.5]
    with pytest.raises(ValueError):
        fb.parse_retention({"data": [{"name": "x", "values": []}]}, 30.0, "123")


def test_instagram_parsing_converts_ms():
    resp = {
        "data": [
            {"name": "views", "values": [{"value": 1500}]},
            {"name": "ig_reels_avg_watch_time", "values": [{"value": 8400}]},
            {"name": "shares", "values": []},
        ]
    }
    assert ig.parse_insights(resp) == {"views": 1500.0, "ig_reels_avg_watch_time_s": 8.4}


def test_graph_get_reports_meta_error():
    def handler(request):
        assert request.url.params["access_token"] == "tok"
        if "bad" in request.url.path:
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth access token."}})
        return httpx.Response(200, json={"length": 10})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert graph_get("123", "tok", "v25.0", client=client) == {"length": 10}
    with pytest.raises(MetaAPIError, match="Invalid OAuth"):
        graph_get("bad", "tok", "v25.0", client=client)
    with pytest.raises(MetaAPIError, match="META_ACCESS_TOKEN"):
        graph_get("123", "", "v25.0", client=client)


FAKE_CLAUDE = """#!{python}
import json, sys
values = {values}
n = len(values) - 1
data = {{"duration_s": 20, "y_axis_max_pct": 100,
        "plot_box": {{"left": 0.1, "top": 0.2, "right": 0.9, "bottom": 0.6}},
        "points": [{{"position": i / n, "retention_pct": v}} for i, v in enumerate(values)],
        "avg_watch_time_s": None, "notes": ""}}
sys.stdin.readline()
out = {{"type": "result", "is_error": False, "result": "", "structured_output": data, "usage": {{}}}}
print(json.dumps(out))
"""


def test_cli_curve_image_end_to_end(tmp_path, monkeypatch):
    from vra import cli
    from vra.config import get_settings

    binary = tmp_path / "claude"
    binary.write_text(FAKE_CLAUDE.format(python=sys.executable, values=decay()))
    binary.chmod(0o755)
    img = tmp_path / "reel.png"
    img.write_bytes(b"\x89PNG fake")
    monkeypatch.setenv("VRA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VRA_CLAUDE_BIN", str(binary))
    monkeypatch.setenv("VRA_LLM_BACKEND", "claude-code")
    get_settings.cache_clear()
    try:
        runner = CliRunner()
        args = ["analyze", "--curve-image", str(img), "--avg-watch-time", "0:09", "--no-llm"]
        r = runner.invoke(cli.app, args)
        assert r.exit_code == 0, r.output
        out = tmp_path / "data" / "reel"
        record = json.loads((out / "curve_image.json").read_text())
        assert record["image"] == "curve_source.png" and (out / "curve_source.png").exists()
        assert record["check"]["reported_avg_watch_s"] == 9.0
        manifest = json.loads((out / "analysis.json").read_text())
        assert manifest["platform"] == "instagram" and manifest["format"] == "reel"
        assert manifest["metrics"]["avg_watch_time_s"] == 9.0
        html = (out / "report.html").read_text()
        assert "curve_source.png" in html and "<polyline" in html

        # Second run reuses the reading: the fake binary is gone, nothing calls the model.
        binary.unlink()
        r = runner.invoke(cli.app, args)
        assert r.exit_code == 0 and "curve_image.json (cache)" in r.output
    finally:
        get_settings.cache_clear()


@pytest.mark.skipif(shutil.which("sips") is None, reason="sips (macOS) needed to make a HEIC")
def test_store_image_converts_heic(tmp_path):
    from PIL import Image

    png = tmp_path / "shot.png"
    Image.new("RGB", (64, 64), (200, 80, 255)).save(png)
    heic = tmp_path / "IMG_0001.HEIC"
    subprocess.run(
        ["sips", "-s", "format", "heic", str(png), "--out", str(heic)], check=True, capture_output=True
    )
    name = cfi.store_image(heic, tmp_path / "out")
    assert name == "curve_source.png"
    assert cfi.image_block(tmp_path / "out" / name)["source"]["media_type"] == "image/png"


def test_outro_detection():
    assert cfi.has_extra_tail(11.1, 7.0) and not cfi.has_extra_tail(12.57, 12.0)
    assert not cfi.has_extra_tail(11.1, None)
    text = "\n".join(
        f"frame:{i} pts:{i} pts_time:{i / 10:.1f}\nlavfi.signalstats.YAVG={76 if i < 71 else 32}"
        for i in range(55, 90)
    )
    samples = cfi.parse_yavg(text)
    assert samples[0] == (5.5, 76.0) and len(samples) == 35
    assert cfi.find_outro_start(samples, 7.0) == 7.1
    assert cfi.find_outro_start([(t, 80.0) for t, _ in samples], 7.0) is None


def test_scan_folder(tmp_path):
    import typer

    from vra.cli import _scan_folder

    d = tmp_path / "GTA VI"
    d.mkdir()
    for name in ("clip.MP4", "IMG_1.HEIC", "IMG_2.png", ".DS_Store", "notes.txt", "stats.txt"):
        (d / name).write_bytes(b"x")
    found = _scan_folder(d)
    assert found["video"].name == "clip.MP4" and found["stats"].name == "stats.txt"
    assert [p.name for p in found["images"]] == ["IMG_1.HEIC", "IMG_2.png"]
    assert "curve" not in found
    (d / "other.mov").write_bytes(b"x")
    with pytest.raises(typer.BadParameter, match="kilka plików"):
        _scan_folder(d)
