"""Per-material performance stats (views, skip rate, likes, shares…) from any source.

Sources: platform APIs, a stats screenshot read by Claude, or a plain `stats.txt` in the material's
folder. Everything is normalised to the canonical names below; rates are fractions (0.12 = 12%).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from vra.analysis import llm

# canonical name -> Polish label
STAT_LABELS: dict[str, str] = {
    "views": "wyświetlenia",
    "reach": "zasięg",
    "likes": "polubienia",
    "comments": "komentarze",
    "shares": "udostępnienia",
    "saves": "zapisania",
    "reposts": "reposty",
    "follows": "nowi obserwujący",
    "interactions": "interakcje",
    "avg_watch_time_s": "średni czas oglądania",
    "total_watch_time_s": "łączny czas oglądania",
    "skip_rate": "współczynnik pominięć",
    "completion_rate": "obejrzane w całości",
}
COUNTS = ("likes", "comments", "shares", "saves", "reposts", "follows")
RATE_LABELS = {f"{k}_rate": f"{STAT_LABELS[k]} / wyświetlenie" for k in COUNTS}
RATE_LABELS["engagement_rate"] = "interakcje / wyświetlenie"
PERCENT_STATS = {"skip_rate", "completion_rate", *RATE_LABELS}

StatName = Literal[
    "views", "reach", "likes", "comments", "shares", "saves", "reposts", "follows", "interactions",
    "avg_watch_time_s", "total_watch_time_s", "skip_rate", "completion_rate",
    "likes_rate", "comments_rate", "shares_rate", "saves_rate", "reposts_rate", "follows_rate",
    "engagement_rate",
]  # fmt: skip
VS_SUFFIX = "_vs_typical"  # +1 above the creator's usual, -1 below (Instagram "Wyższy/Niższy")

ALIASES: dict[str, str] = {
    # Graph API / older keys
    "saved": "saves",
    "ig_reels_avg_watch_time_s": "avg_watch_time_s",
    "ig_reels_video_view_total_time_s": "total_watch_time_s",
    "total_interactions": "interactions",
    "subscribersgained": "follows",
    "subscribers_gained": "follows",
    # Polish / English labels in a stats.txt
    "wyswietlenia": "views",
    "odtworzenia": "views",
    "plays": "views",
    "zasieg": "reach",
    "konta_objete_zasiegiem": "reach",
    "polubienia": "likes",
    "lajki": "likes",
    "serduszka": "likes",
    "komentarze": "comments",
    "udostepnienia": "shares",
    "zapisania": "saves",
    "zapisy": "saves",
    "ulubione": "saves",
    "favorites": "saves",
    "reposty": "reposts",
    "obserwujacy": "follows",
    "nowi_obserwujacy": "follows",
    "subskrypcje": "follows",
    "interakcje": "interactions",
    "sredni_czas_ogladania": "avg_watch_time_s",
    "avg_watch_time": "avg_watch_time_s",
    "laczny_czas_ogladania": "total_watch_time_s",
    "wspolczynnik_pominiec": "skip_rate",
    "pominiecia": "skip_rate",
    "skip": "skip_rate",
    "obejrzane_w_calosci": "completion_rate",
    "wspolczynnik_udostepnien": "shares_rate",
    "wspolczynnik_polubien": "likes_rate",
    "wspolczynnik_zapisan": "saves_rate",
    "wskaznik_repostowania": "reposts_rate",
    "wspolczynnik_repostowania": "reposts_rate",
    "wspolczynnik_komentarzy": "comments_rate",
    "wspolczynnik_zaangazowania": "engagement_rate",
    "full_video_watched": "completion_rate",
}


def _key(name: str) -> str:
    text = name.strip().lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text


def canonical(name: str) -> str | None:
    key = _key(name)
    if key in STAT_LABELS or key in RATE_LABELS:
        return key
    return ALIASES.get(key)


_MULT = {"k": 1e3, "tys": 1e3, "tys.": 1e3, "m": 1e6, "mln": 1e6, "mln.": 1e6, "mld": 1e9}


def parse_value(text: str, name: str) -> float | None:
    """'1,2 tys.' -> 1200, '12.5K' -> 12500, '45%' -> 0.45 (for rates), '0:09' -> 9."""
    raw = text.strip().lower().replace("\u00a0", " ")
    if not raw:
        return None
    if ":" in raw and name.endswith("_s"):
        parts = [float(p) for p in raw.split(":")]
        seconds = 0.0
        for p in parts:
            seconds = seconds * 60 + p
        return seconds
    pct = raw.endswith("%")
    raw = raw.rstrip("%").strip()
    if name.endswith("_s"):
        raw = re.sub(r"\s*(s|sek\.?|sekund[ay]?)$", "", raw)
    m = re.fullmatch(r"([\d\s.,]+?)\s*([a-z.]*)", raw)
    if not m:
        return None
    number, unit = m.group(1).replace(" ", ""), m.group(2)
    if unit and unit not in _MULT:
        return None
    if "," in number and "." in number:
        number = (
            number.replace(",", "")
            if number.rfind(".") > number.rfind(",")
            else number.replace(".", "").replace(",", ".")
        )
    elif "." in number and name not in PERCENT_STATS and not name.endswith("_s"):
        # counts are whole numbers: "1.234" is a thousands separator, "1.2" a decimal
        head, _, tail = number.rpartition(".")
        number = number.replace(".", "") if len(tail) == 3 and not unit else number
    elif "," in number:
        # "1,2" (decimal) vs "1,234" (thousands)
        head, _, tail = number.rpartition(",")
        number = number.replace(",", "") if len(tail) == 3 and not unit else f"{head.replace(',', '')}.{tail}"
    value = float(number) * _MULT.get(unit, 1.0)
    if name in PERCENT_STATS and (pct or value > 1):
        value /= 100.0
    return value


def normalize(values: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in values.items():
        name = canonical(k)
        if name is None or v is None:
            continue
        val = parse_value(v, name) if isinstance(v, str) else float(v)
        if val is not None:
            out.setdefault(name, val)
    return out


def with_rates(stats: dict[str, float]) -> dict[str, float]:
    """Adds per-view rates (likes_rate…, engagement_rate) when views are known."""
    out = dict(stats)
    views = stats.get("views")
    if not views:
        rates = [
            out[f"{k}_rate"]
            for k in ("likes", "comments", "shares", "saves", "reposts")
            if f"{k}_rate" in out
        ]
        if rates and "engagement_rate" not in out:
            out["engagement_rate"] = sum(rates)
        return out
    for k in COUNTS:
        if k in stats:
            out.setdefault(f"{k}_rate", stats[k] / views)
    engaged = [stats[k] for k in ("likes", "comments", "shares", "saves", "reposts") if k in stats]
    if engaged:
        out.setdefault("engagement_rate", sum(engaged) / views)
    return out


def read_style(path: Path) -> str | None:
    """`styl: inspiracyjna` line of a stats.txt -> canonical style, if any."""
    from vra.analysis.prompts import parse_style

    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*(styl|style|format)\s*[:=]\s*(.+)$", line.split("#", 1)[0], re.IGNORECASE)
        if m:
            return parse_style(m.group(2))
    return None


def parse_stats_file(path: Path) -> dict[str, float]:
    """`klucz: wartość` per line (also `=`), e.g. `wyświetlenia: 12,3 tys.`; # comments allowed."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^(.+?)\s*[:=]\s*(.+)$", line)
        if m:
            values[m.group(1)] = m.group(2)
    out = normalize(values)
    flag = next((v for k, v in values.items() if _key(k) == "hit"), None)
    if flag is not None and _key(flag) in ("tak", "yes", "1", "true"):
        out["hit"] = 1.0
    return out


def published_date(reading: ScreenReading, today: date | None = None) -> str | None:
    """ISO date; a missing year is the latest one that does not put the date in the future."""
    if not reading.published_day or not reading.published_month:
        return None
    today = today or date.today()
    year = reading.published_year or today.year
    try:
        d = date(year, reading.published_month, reading.published_day)
        if reading.published_year is None and d > today:
            d = date(year - 1, reading.published_month, reading.published_day)
    except ValueError:
        return None
    return d.isoformat()


def read_published(path: Path) -> str | None:
    """`data: 2026-11-26` (also 26.11.2026) in stats.txt → ISO date."""
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*(data|data publikacji|opublikowano|published)\s*[:=]\s*(\S+)", line, re.I)
        if not m:
            continue
        raw = m.group(2)
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(raw, fmt).date().isoformat()
            except ValueError:
                pass
    return None


def label(name: str) -> str:
    return STAT_LABELS.get(name) or RATE_LABELS.get(name) or name


def format_value(name: str, value: float) -> str:
    if name in PERCENT_STATS:
        return f"{value * 100:.1f}%".replace(".", ",")
    if name.endswith("_s"):
        if value >= 3600:
            return f"{value / 3600:,.0f} h".replace(",", " ")
        if value >= 60:
            return f"{int(value // 60)}:{int(value % 60):02d}"
        return f"{value:.1f} s".replace(".", ",")
    if value >= 1e6:
        return f"{value / 1e6:.1f} mln".replace(".", ",")
    if value >= 1e4:
        return f"{value / 1e3:.1f}".replace(".", ",") + " tys."
    return f"{value:,.0f}".replace(",", " ")


# --- screenshots -------------------------------------------------------------------------------


class StatItem(BaseModel):
    name: StatName
    value: float = Field(description="Liczba bez skrótów (1,2 tys. → 1200); procenty jako ułamek 0–1.")
    vs_typical: Literal["higher", "lower"] | None = Field(
        None, description="Jeśli aplikacja porównuje z typowymi materiałami (np. „Wyższy”/„Niższy”)."
    )


class ScreenReading(BaseModel):
    kind: Literal["retention_chart", "stats", "both", "other"] = Field(
        description="retention_chart: wykres utrzymania uwagi; stats: liczby statystyk; both: jedno i drugie."
    )
    platform: Literal["instagram", "tiktok", "youtube", "facebook", "unknown"]
    stats: list[StatItem]
    published_day: int | None = Field(None, description="Dzień publikacji materiału, jeśli widać datę.")
    published_month: int | None = Field(None, description="Miesiąc publikacji 1–12, jeśli widać datę.")
    published_year: int | None = Field(None, description="Rok publikacji, tylko jeśli jest napisany.")


SCREEN_SYSTEM = """\
Odczytujesz screenshoty statystyk rolek i filmów z aplikacji (Instagram, TikTok, YouTube Studio, \
Facebook). Przepisujesz liczby dokładnie, bez zgadywania i bez liczenia własnych wskaźników."""

SCREEN_TASK = """\
Co jest na tym screenshocie?
- kind: czy jest wykres utrzymania uwagi (krzywa retencji w czasie), liczby statystyk, oba, czy nic z tego.
- stats: tylko liczby, które widać. Nazwy: views (wyświetlenia/odtworzenia), reach (zasięg/konta objęte \
zasięgiem), likes, comments, shares (udostępnienia), saves (zapisania/ulubione), reposts, follows \
(nowi obserwujący/subskrypcje), interactions (interakcje łącznie), avg_watch_time_s, \
total_watch_time_s (w sekundach), skip_rate (współczynnik pominięć), completion_rate (obejrzane \
w całości). Gdy aplikacja podaje wskaźnik na wyświetlenie zamiast liczby (np. „Współczynnik \
udostępnień 2,1%”), użyj likes_rate, comments_rate, shares_rate, saves_rate, reposts_rate, \
follows_rate albo engagement_rate.
- Gdy widać i liczbę, i wskaźnik (np. „Udostępnienia 1 012” i „Współczynnik udostępnień 2,1%”), \
podaj oba: shares i shares_rate. Reposty to reposts.
- Skróty rozwiń (1,2 tys. → 1200, 3,4 mln → 3400000), procenty podaj jako ułamek (42% → 0.42).
- vs_typical: „Wyższy” → higher, „Niższy” → lower, gdy aplikacja tak porównuje; inaczej null.
- published_*: data publikacji materiału, jeśli ją widać (np. „Opublikowano 26 listopada”, \
„26 lis”). Rok tylko, gdy jest napisany; inaczej null. Gdy daty nie ma, wszystkie trzy null.
- Pomiń liczby dotyczące innych okresów albo innych materiałów."""


def image_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def read_screen(client: Any, image: Path, *, model: str) -> tuple[ScreenReading, llm.Usage]:
    from vra.sources.curve_from_image import image_block

    res = llm.call_structured(
        client,
        model=model,
        system=SCREEN_SYSTEM,
        content=[image_block(image), {"type": "text", "text": SCREEN_TASK}],
        schema=ScreenReading,
        effort="medium",
    )
    if res.parsed is None:
        raise llm.LLMError(f"Nie udało się odczytać screenshota {image.name}: {res.warning}")
    return res.parsed, res.usage


def screen_stats(reading: ScreenReading) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in reading.stats:
        out.setdefault(item.name, item.value)
        if item.vs_typical:
            out.setdefault(item.name + VS_SUFFIX, 1.0 if item.vs_typical == "higher" else -1.0)
    return out


ORDER = [
    "views", "reach", "skip_rate", "completion_rate", "avg_watch_time_s", "likes", "likes_rate",
    "comments", "comments_rate", "shares", "shares_rate", "saves", "saves_rate", "reposts",
    "reposts_rate", "follows", "follows_rate", "interactions", "engagement_rate", "total_watch_time_s",
]  # fmt: skip


def rows(metrics: dict[str, float]) -> list[dict]:
    """[{name, label, value, vs}] in display order; vs is "higher" / "lower" / None."""
    names = [k for k in ORDER if k in metrics]
    names += [k for k in metrics if k not in ORDER and not k.endswith(VS_SUFFIX) and canonical(k)]
    out = []
    for k in names:
        vs = metrics.get(k + VS_SUFFIX)
        out.append(
            {
                "name": k,
                "label": label(k),
                "value": format_value(k, metrics[k]),
                "vs": None if vs is None else "higher" if vs > 0 else "lower",
            }
        )
    return out


def describe(metrics: dict[str, float]) -> str:
    """One line for prompts: 'wyświetlenia 12,3 tys., współczynnik pominięć 45,6% (niższy niż zwykle)…'."""
    vs_text = {"higher": " (wyższy niż zwykle)", "lower": " (niższy niż zwykle)"}
    return ", ".join(f"{r['label']} {r['value']}{vs_text.get(r['vs'], '')}" for r in rows(metrics))
