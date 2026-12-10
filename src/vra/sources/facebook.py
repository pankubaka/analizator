"""Facebook Reels / videos: retention curve from Graph API `video_insights`.

`post_video_retention_graph` (Reels) and `total_video_retention_graph` (regular videos) return
the share of plays still watching at evenly spaced segments of the video.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from vra.curve.model import RetentionCurve
from vra.sources.meta import MetaAPIError, graph_get

RETENTION_METRICS = ("post_video_retention_graph", "total_video_retention_graph")


class FacebookMeta(BaseModel):
    video_id: str
    title: str | None
    duration_s: float
    created_time: str | None = None


def parse_video(resp: dict, video_id: str) -> FacebookMeta:
    if "length" not in resp:
        raise ValueError(f"Wideo {video_id}: Graph API nie zwrócił długości.")
    title = resp.get("title") or (resp.get("description") or "").split("\n")[0][:120] or None
    return FacebookMeta(
        video_id=video_id,
        title=title,
        duration_s=float(resp["length"]),
        created_time=resp.get("created_time"),
    )


def parse_retention(resp: dict, duration: float, video_id: str) -> RetentionCurve:
    """{"data": [{"name": ..., "values": [{"value": {"0": 1.0, "1": 0.93, ...}}]}]} -> curve."""
    for item in resp.get("data", []):
        values = item.get("values") or []
        value = values[0].get("value") if values else None
        if not isinstance(value, dict) or len(value) < 2:
            continue
        pairs = sorted((int(k), float(v)) for k, v in value.items())
        n = pairs[-1][0]
        rs = [v for _, v in pairs]
        scale = 100.0 if max(rs) > 5 else 1.0  # percentages in some responses
        return RetentionCurve(
            t=[k / n * duration for k, _ in pairs],
            retention=[v / scale for v in rs],
            duration=duration,
            source=f"facebook:{video_id}:{item.get('name')}",
        )
    raise ValueError(f"Facebook nie zwrócił krzywej retencji dla {video_id} (za mało odtworzeń?).")


def fetch_meta(token: str, video_id: str, version: str, client: Any = None) -> FacebookMeta:
    resp = graph_get(video_id, token, version, {"fields": "title,description,length,created_time"}, client)
    return parse_video(resp, video_id)


def fetch_curve(token: str, meta: FacebookMeta, version: str, client: Any = None) -> RetentionCurve:
    last: Exception | None = None
    for metric in RETENTION_METRICS:
        try:
            resp = graph_get(f"{meta.video_id}/video_insights", token, version, {"metric": metric}, client)
            return parse_retention(resp, meta.duration_s, meta.video_id)
        except (ValueError, MetaAPIError) as e:
            last = e
    raise ValueError(str(last))
