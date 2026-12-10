"""Retention over publish date for one platform: geometry for an inline SVG line chart."""

from __future__ import annotations

import math
from datetime import date

from vra.patterns.aggregate import VideoRow

W, H = 680, 260
LEFT, RIGHT, TOP, BOTTOM = 44, 124, 16, 34  # right margin holds the end labels
SERIES = [
    ("average_retention", "średnia retencja", "s1"),
    ("retention_3s", "po 3 s", "s2"),
]
MONTHS = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def trend(videos: list[VideoRow]) -> dict:
    dated = sorted(
        (v for v in videos if v.published_at and v.average_retention is not None),
        key=lambda v: v.published_at,
    )
    undated = [v.title for v in videos if not v.published_at]
    if len(dated) < 2:
        return {"ready": False, "undated": undated, "dated": len(dated)}

    days = [date.fromisoformat(v.published_at).toordinal() for v in dated]
    d0, d1 = days[0], days[-1]
    span = max(d1 - d0, 1)
    values = [getattr(v, k) for v in dated for k, _, _ in SERIES if getattr(v, k) is not None]
    lo = max(0.0, math.floor(min(values) * 10 - 0.5) / 10)
    hi = min(1.5, math.ceil(max(values) * 10 + 0.5) / 10)
    pw, ph = W - LEFT - RIGHT, H - TOP - BOTTOM

    def x(day: int) -> float:
        return LEFT + (day - d0) / span * pw if d1 > d0 else LEFT + pw / 2

    def y(v: float) -> float:
        return TOP + (hi - v) / (hi - lo) * ph

    series = []
    for key, label, cls in SERIES:
        pts = [
            (x(d), y(getattr(v, key)), v)
            for d, v in zip(days, dated, strict=True)
            if getattr(v, key) is not None
        ]
        if not pts:
            continue
        series.append(
            {
                "label": label,
                "cls": cls,
                "path": " ".join(
                    f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}" for i, (px, py, _) in enumerate(pts)
                ),
                "points": [{"x": px, "y": py} for px, py, _ in pts],
                "end": {"x": pts[-1][0], "y": pts[-1][1]},
            }
        )
    # keep the two end labels from overlapping
    if len(series) == 2 and abs(series[0]["end"]["y"] - series[1]["end"]["y"]) < 14:
        top, bottom = sorted(series, key=lambda s: s["end"]["y"])
        mid = (top["end"]["y"] + bottom["end"]["y"]) / 2
        top["end"] = {**top["end"], "ly": mid - 7}
        bottom["end"] = {**bottom["end"], "ly": mid + 7}
    for s in series:
        s["end"].setdefault("ly", s["end"]["y"])

    step = 0.1 if hi - lo <= 0.6 else 0.2
    grid = []
    g = lo
    while g <= hi + 1e-9:
        grid.append({"y": y(g), "label": f"{g * 100:.0f}%"})
        g = round(g + step, 3)
    ticks = [{"x": x(days[0]), "label": _day(dated[0].published_at)}]
    if d1 > d0:
        ticks.append({"x": x(days[-1]), "label": _day(dated[-1].published_at)})

    columns = [
        {
            "x": x(d),
            "title": v.title,
            "date": _day(v.published_at),
            "avg": v.average_retention,
            "r3": v.retention_3s,
            "views": v.stats.get("views"),
        }
        for d, v in zip(days, dated, strict=True)
    ]
    first, last = dated[0].average_retention, dated[-1].average_retention
    return {
        "ready": True,
        "w": W,
        "h": H,
        "left": LEFT,
        "right": W - RIGHT,
        "bottom": H - BOTTOM,
        "series": series,
        "grid": grid,
        "ticks": ticks,
        "columns": columns,
        "undated": undated,
        "change_pp": (last - first) * 100,
        "n": len(dated),
    }
