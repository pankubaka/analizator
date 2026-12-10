import json
from types import SimpleNamespace

import pytest

from vra.sources import stats as st


@pytest.mark.parametrize(
    ("text", "name", "value"),
    [
        ("1,2 tys.", "views", 1200),
        ("12.5K", "views", 12500),
        ("1 234", "views", 1234),
        ("1.234", "views", 1234),
        ("3,4 mln", "views", 3_400_000),
        ("45,6%", "skip_rate", 0.456),
        ("45,6", "skip_rate", 0.456),
        ("0:09", "avg_watch_time_s", 9),
        ("9,4 s", "avg_watch_time_s", 9.4),
        ("abc", "views", None),
    ],
)
def test_parse_value(text, name, value):
    got = st.parse_value(text, name)
    assert got == (pytest.approx(value) if value is not None else None)


def test_normalize_aliases_and_rates():
    m = st.normalize(
        {
            "Wyświetlenia": "10 tys.",
            "Polubienia": "500",
            "saved": 20,
            "Współczynnik pominięć": "38%",
            "Współczynnik udostępnień": "2,1%",
            "nonsense": 5,
        }
    )
    assert m == {"views": 10000, "likes": 500, "saves": 20, "skip_rate": 0.38, "shares_rate": 0.021}
    r = st.with_rates(m)
    assert r["likes_rate"] == 0.05 and r["shares_rate"] == 0.021
    assert r["engagement_rate"] == pytest.approx(0.052)
    only_rates = st.with_rates({"likes_rate": 0.018, "shares_rate": 0.021})
    assert only_rates["engagement_rate"] == pytest.approx(0.039)


def test_stats_file(tmp_path):
    f = tmp_path / "stats.txt"
    f.write_text("# z aplikacji\nWyświetlenia: 12,3 tys.\nudostępnienia = 250\nśredni czas oglądania: 0:07\n")
    assert st.parse_stats_file(f) == {"views": 12300, "shares": 250, "avg_watch_time_s": 7}


def test_screen_stats_and_rows():
    reading = st.ScreenReading(
        kind="stats",
        platform="instagram",
        stats=[
            st.StatItem(name="skip_rate", value=0.456, vs_typical="lower"),
            st.StatItem(name="shares_rate", value=0.021, vs_typical="higher"),
        ],
    )
    m = st.screen_stats(reading)
    assert m == {
        "skip_rate": 0.456,
        "skip_rate_vs_typical": -1.0,
        "shares_rate": 0.021,
        "shares_rate_vs_typical": 1.0,
    }
    rows = st.rows(m)
    assert [r["name"] for r in rows] == ["skip_rate", "shares_rate"]
    assert rows[0]["value"] == "45,6%" and rows[0]["vs"] == "lower"
    assert "niższy niż zwykle" in st.describe(m)


class FakeScreens:
    """Answers ScreenReading for stats images; counts calls."""

    def __init__(self, kinds):
        self.kinds = kinds  # list of kinds in call order
        self.calls = 0
        self.beta = SimpleNamespace(messages=self)

    def parse(self, **kw):
        kind = self.kinds[self.calls]
        self.calls += 1
        items = [] if kind == "retention_chart" else [st.StatItem(name="skip_rate", value=0.4)]
        inst = st.ScreenReading(kind=kind, platform="instagram", stats=items)
        usage = SimpleNamespace(
            input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0
        )
        text = SimpleNamespace(type="text", text=inst.model_dump_json())
        return SimpleNamespace(
            parsed_output=inst, content=[text], usage=usage, stop_reason="end_turn", model="m"
        )


def test_read_screens_picks_chart_and_caches(tmp_path, monkeypatch):
    from PIL import Image

    from vra import cli
    from vra.config import Settings

    imgs = []
    for name in ("a_stats.png", "b_chart.png"):
        p = tmp_path / name
        Image.new("RGB", (8, 8), (len(imgs) * 50, 0, 0)).save(p)
        imgs.append(p)
    fake = FakeScreens(["stats", "retention_chart"])
    monkeypatch.setattr(cli, "_llm_client", lambda settings: (fake, 1))
    settings = Settings(VRA_DATA_DIR=tmp_path / "data")
    out = tmp_path / "data" / "x"
    chart, metrics, _ = cli._read_screens(settings, imgs, out, force=False)
    assert chart.name == "b_chart.png" and metrics == {"skip_rate": 0.4}
    cached = json.loads((out / "screens.json").read_text())
    assert {v["file"] for v in cached.values()} == {"a_stats.png", "b_chart.png"}
    chart, _, _ = cli._read_screens(settings, imgs, out, force=False)
    assert chart.name == "b_chart.png" and fake.calls == 2  # second run from cache


def test_style_parsing(tmp_path):
    from vra.analysis.prompts import parse_style

    assert parse_style("inspiracyjna na muzyce z trendu") == "inspirational"
    assert parse_style("Scenka") == "skit" and parse_style("gadająca głowa") == "talking_head"
    assert parse_style("xyz") is None
    f = tmp_path / "stats.txt"
    f.write_text("wyświetlenia: 10 tys.\nstyl: inspiracyjna\n")
    assert st.read_style(f) == "inspirational"
    assert st.parse_stats_file(f) == {"views": 10_000}


def test_format_times():
    assert st.format_value("avg_watch_time_s", 194) == "3:14"
    assert st.format_value("avg_watch_time_s", 9.4) == "9,4 s"
    assert st.format_value("total_watch_time_s", 507300) == "141 h"


def test_published_dates(tmp_path):
    from datetime import date

    from vra.sources import stats as st

    r = st.ScreenReading(kind="stats", platform="instagram", stats=[], published_day=26, published_month=11)
    assert st.published_date(r, today=date(2026, 12, 10)) == "2026-11-26"
    r.published_month = 12
    r.published_day = 20
    assert st.published_date(r, today=date(2026, 12, 10)) == "2025-12-20"
    f = tmp_path / "stats.txt"
    f.write_text("wyświetlenia: 1200\ndata: 26.11.2026\n", encoding="utf-8")
    assert st.read_published(f) == "2026-11-26"
