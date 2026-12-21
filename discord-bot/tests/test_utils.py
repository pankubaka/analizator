from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from gamebot.utils import (
    chunk_text,
    format_duration,
    format_minutes,
    level_from_xp,
    parse_duration,
    parse_when,
    plural,
    render_template,
    total_xp_for_level,
    xp_for_next_level,
)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("10m", 600), ("1h30m", 5400), ("2d", 172800), ("1tyg", 604800), ("45s", 45), ("15", 900), ("2 h", 7200)],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "abc", "10x", "h", "0m", "20:00"])
def test_parse_duration_invalid(text):
    assert parse_duration(text) is None


def test_plural_and_format():
    assert plural(1, "minuta", "minuty", "minut") == "minuta"
    assert plural(3, "minuta", "minuty", "minut") == "minuty"
    assert plural(12, "minuta", "minuty", "minut") == "minut"
    assert plural(22, "minuta", "minuty", "minut") == "minuty"
    assert format_duration(3660) == "1 godzina 1 minuta"
    assert format_duration(0) == "0 sekund"
    assert format_minutes(750) == "12 h 30 min"
    assert format_minutes(45) == "45 min"


def test_levels_roundtrip():
    assert xp_for_next_level(0) == 100
    for level in range(30):
        xp = total_xp_for_level(level)
        assert level_from_xp(xp)[0] == level
        assert level_from_xp(xp + xp_for_next_level(level) - 1)[0] == level


def test_render_template_is_safe():
    assert render_template("Hej {user}, {unknown}!", user="Kuba") == "Hej Kuba, {unknown}!"
    assert render_template("zepsute {", user="x") == "zepsute {"


def test_parse_when():
    tz = ZoneInfo("Europe/Warsaw")
    now = datetime(2026, 12, 21, 12, 0, tzinfo=tz).astimezone(UTC)
    assert parse_when("2026-12-24 20:00", now) == datetime(2026, 12, 24, 20, 0, tzinfo=tz)
    assert parse_when("24.12 20:00", now) == datetime(2026, 12, 24, 20, 0, tzinfo=tz)
    assert parse_when("5.01 18:30", now) == datetime(2027, 1, 5, 18, 30, tzinfo=tz)
    assert parse_when("jutro 19:30", now) == datetime(2026, 12, 22, 19, 30, tzinfo=tz)
    assert parse_when("20:00", now) == datetime(2026, 12, 21, 20, 0, tzinfo=tz)
    assert parse_when("10:00", now) == datetime(2026, 12, 22, 10, 0, tzinfo=tz)
    assert parse_when("za 2h", now) == datetime(2026, 12, 21, 14, 0, tzinfo=tz)
    assert parse_when("kiedyś", now) is None
    assert parse_when("31.02 10:00", now) is None


def test_chunk_text():
    text = "\n".join(f"linia {i}" for i in range(1000))
    chunks = chunk_text(text, 500)
    assert all(len(c) <= 500 for c in chunks)
    assert "".join(chunks) == text
