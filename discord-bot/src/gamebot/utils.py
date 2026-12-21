"""Small pure helpers shared across modules (no Discord or network imports)."""

import re
import string
from datetime import UTC, datetime

_DURATION_RE = re.compile(r"(\d+)\s*(tyg|t|w|d|h|godz|g|min|m|s)", re.IGNORECASE)
_UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "min": 60,
    "h": 3600,
    "g": 3600,
    "godz": 3600,
    "d": 86400,
    "w": 604800,
    "t": 604800,
    "tyg": 604800,
}


def parse_duration(text: str) -> int | None:
    """Parse durations like ``10m``, ``1h30m``, ``2d``, ``1tyg`` into seconds.

    Returns None when nothing in the text looks like a duration.
    """
    text = text.strip().lower().replace(" ", "")
    if not text:
        return None
    if text.isdigit():  # bare number = minutes
        return int(text) * 60
    total = 0
    consumed = 0
    for match in _DURATION_RE.finditer(text):
        total += int(match.group(1)) * _UNIT_SECONDS[match.group(2).lower()]
        consumed += len(match.group(0))
    if consumed != len(text) or total <= 0:
        return None
    return total


def plural(n: int, one: str, few: str, many: str) -> str:
    """Polish plural form: 1 minuta, 2 minuty, 5 minut."""
    n = abs(n)
    if n == 1:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def format_duration(seconds: int | float) -> str:
    seconds = int(seconds)
    parts = []
    for size, forms in (
        (86400, ("dzień", "dni", "dni")),
        (3600, ("godzina", "godziny", "godzin")),
        (60, ("minuta", "minuty", "minut")),
        (1, ("sekunda", "sekundy", "sekund")),
    ):
        value, seconds = divmod(seconds, size)
        if value:
            parts.append(f"{value} {plural(value, *forms)}")
        if len(parts) == 2:
            break
    return " ".join(parts) or "0 sekund"


def format_minutes(minutes: int) -> str:
    """Playtime like ``12 h 30 min``."""
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def render_template(template: str, **values: object) -> str:
    """str.format that leaves unknown placeholders untouched and never raises."""
    try:
        return string.Formatter().vformat(template, (), _SafeDict(**values))
    except (ValueError, IndexError):
        return template


def now_ts() -> float:
    return datetime.now(UTC).timestamp()


# Levels ---------------------------------------------------------------------


def xp_for_next_level(level: int) -> int:
    """XP needed to go from ``level`` to ``level + 1``."""
    return 5 * level * level + 50 * level + 100


def total_xp_for_level(level: int) -> int:
    return sum(xp_for_next_level(lvl) for lvl in range(level))


def level_from_xp(xp: int) -> tuple[int, int, int]:
    """Return (level, xp into current level, xp needed for next level)."""
    level = 0
    remaining = xp
    while remaining >= xp_for_next_level(level):
        remaining -= xp_for_next_level(level)
        level += 1
    return level, remaining, xp_for_next_level(level)


def progress_bar(current: int, total: int, width: int = 12) -> str:
    filled = 0 if total <= 0 else min(width, round(width * current / total))
    return "▰" * filled + "▱" * (width - filled)


def chunk_text(text: str, limit: int = 1900) -> list[str]:
    """Split long text on line boundaries to fit Discord's message limit."""
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current.strip():
        chunks.append(current)
    return chunks or [""]


# Dates -----------------------------------------------------------------------

_TIME_RE = re.compile(r"(\d{1,2})[:.](\d{2})$")


def parse_when(text: str, now: datetime, tz_name: str = "Europe/Warsaw") -> datetime | None:
    """Parse a start time typed by a user (Polish conventions) into an aware datetime.

    Accepts: ``2026-12-24 20:00``, ``24.12.2026 20:00``, ``24.12 20:00``, ``jutro 20:00``,
    ``dziś 21:30``, ``20:00`` (today, or tomorrow if already past), and durations like ``2h``.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(tz_name)
    local_now = now.astimezone(tz)
    text = text.strip().lower()
    for prefix in ("za ", "in "):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if (seconds := parse_duration(text)) and not _TIME_RE.search(text):
        return local_now + timedelta(seconds=seconds)

    parts = text.split()
    time_part = parts[-1] if parts else ""
    match = _TIME_RE.match(time_part)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    date_part = " ".join(parts[:-1])
    day = local_now.date()
    try:
        if date_part in ("", "dzis", "dziś", "dzisiaj"):
            pass
        elif date_part == "jutro":
            day = day + timedelta(days=1)
        elif date_part == "pojutrze":
            day = day + timedelta(days=2)
        elif re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", date_part):
            y, m, d = map(int, date_part.split("-"))
            day = day.replace(year=y, month=m, day=d)
        elif re.fullmatch(r"\d{1,2}\.\d{1,2}(\.\d{4})?", date_part):
            bits = list(map(int, date_part.split(".")))
            day = day.replace(day=1).replace(month=bits[1], day=bits[0], year=bits[2] if len(bits) == 3 else day.year)
            if len(bits) == 2 and day < local_now.date():
                day = day.replace(year=day.year + 1)
        else:
            return None
    except ValueError:
        return None
    result = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
    if date_part == "" and result <= local_now:
        result += timedelta(days=1)
    return result
