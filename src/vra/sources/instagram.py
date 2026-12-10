"""Instagram Reels: aggregate metrics from the Graph API (the retention curve is not available).

Used as context for diagnoses and to sanity-check the curve read from a screenshot.
"""

from __future__ import annotations

from typing import Any

from vra.sources.meta import graph_get

REEL_METRICS = (
    "views",
    "reach",
    "saved",
    "shares",
    "ig_reels_avg_watch_time",
    "ig_reels_video_view_total_time",
)
MS_METRICS = {"ig_reels_avg_watch_time", "ig_reels_video_view_total_time"}  # reported in milliseconds


def parse_insights(resp: dict) -> dict[str, float]:
    """{"data": [{"name": ..., "values": [{"value": 123}]}]} -> {name: value}, times in seconds."""
    out: dict[str, float] = {}
    for item in resp.get("data", []):
        values = item.get("values") or []
        if not values or not isinstance(values[0].get("value"), int | float):
            continue  # metrics without data come back empty
        value = float(values[0]["value"])
        name = item["name"]
        if name in MS_METRICS:
            name, value = name.replace("_time", "_time_s"), value / 1000.0
        out[name] = value
    return out


def fetch_reel_metrics(token: str, media_id: str, version: str, client: Any = None) -> dict[str, float]:
    resp = graph_get(f"{media_id}/insights", token, version, {"metric": ",".join(REEL_METRICS)}, client)
    return parse_insights(resp)
