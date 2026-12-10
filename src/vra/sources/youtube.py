"""YouTube Analytics API v2 (retention curve) + Data API v3 (metadata), OAuth token in ~/.vra/.

Parsing functions are pure; network calls are isolated in `authorize`, `fetch_*`.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from vra.curve.model import RetentionCurve

SCOPES = [
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
]
TOKEN_FILE = "youtube_token.json"


class YouTubeMeta(BaseModel):
    video_id: str
    title: str
    duration_s: float
    published_at: str  # ISO date-time
    channel_id: str | None = None
    stats: dict[str, float] = {}  # views / likes / comments from Data API `statistics`
    thumbnail_url: str | None = None


class YouTubeAuthError(RuntimeError):
    pass


def parse_iso_duration(value: str) -> float:
    """ISO 8601 duration as used by the Data API (e.g. PT1H2M3S) -> seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value)
    if not m:
        raise ValueError(f"unsupported duration: {value}")
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


def _best_thumbnail(thumbs: dict) -> str | None:
    for size in ("maxres", "standard", "high", "medium", "default"):
        if thumbs.get(size, {}).get("url"):
            return thumbs[size]["url"]
    return None


def parse_video_resource(resp: dict, video_id: str) -> YouTubeMeta:
    items = resp.get("items") or []
    if not items:
        raise ValueError(f"film {video_id} nie istnieje albo nie należy do zalogowanego konta")
    it = items[0]
    raw = it.get("statistics") or {}
    names = {"viewCount": "views", "likeCount": "likes", "commentCount": "comments"}
    stats = {names[k]: float(v) for k, v in raw.items() if k in names}
    return YouTubeMeta(
        video_id=video_id,
        title=it["snippet"]["title"],
        duration_s=parse_iso_duration(it["contentDetails"]["duration"]),
        published_at=it["snippet"]["publishedAt"],
        channel_id=it["snippet"].get("channelId"),
        stats=stats,
        thumbnail_url=_best_thumbnail(it["snippet"].get("thumbnails") or {}),
    )


def parse_retention_report(resp: dict, duration: float, video_id: str) -> RetentionCurve:
    """reports.query response with dimensions=elapsedVideoTimeRatio -> curve in seconds."""
    cols = [h["name"] for h in resp.get("columnHeaders", [])]
    rows = resp.get("rows") or []
    if not rows:
        raise ValueError(
            "YouTube nie zwrócił krzywej retencji (zbyt mało wyświetleń albo dane jeszcze się liczą)."
        )
    i_ratio = cols.index("elapsedVideoTimeRatio")
    i_ret = cols.index("audienceWatchRatio")
    i_rel = cols.index("relativeRetentionPerformance") if "relativeRetentionPerformance" in cols else None
    rows = sorted(rows, key=lambda r: r[i_ratio])
    return RetentionCurve(
        t=[float(r[i_ratio]) * duration for r in rows],
        retention=[float(r[i_ret]) for r in rows],
        relative_performance=[float(r[i_rel]) for r in rows] if i_rel is not None else None,
        duration=duration,
        source=f"youtube:{video_id}",
    )


def token_path(home: Path) -> Path:
    return home / TOKEN_FILE


def authorize(client_secrets: Path, home: Path) -> Path:
    """Interactive OAuth in the browser; stores the token in ~/.vra/."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secrets = client_secrets.expanduser()
    if not secrets.exists():
        raise YouTubeAuthError(
            f"Brak pliku {secrets}. Utwórz klienta OAuth (Aplikacja komputerowa) w Google Cloud Console "
            "z włączonymi YouTube Analytics API i YouTube Data API v3 i zapisz pobrany JSON pod tą ścieżką."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True)
    home.mkdir(parents=True, exist_ok=True)
    dst = token_path(home)
    dst.write_text(creds.to_json(), encoding="utf-8")
    dst.chmod(0o600)
    return dst


def load_credentials(home: Path) -> Any:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    p = token_path(home)
    if not p.exists():
        raise YouTubeAuthError("Brak tokenu YouTube. Uruchom najpierw: uv run vra auth youtube")
    creds = Credentials.from_authorized_user_file(str(p), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            p.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise YouTubeAuthError("Token YouTube wygasł. Uruchom ponownie: uv run vra auth youtube")
    return creds


def fetch_metadata(creds: Any, video_id: str) -> YouTubeMeta:
    from googleapiclient.discovery import build

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    resp = yt.videos().list(part="snippet,contentDetails,statistics", id=video_id).execute()
    return parse_video_resource(resp, video_id)


def fetch_curve(creds: Any, meta: YouTubeMeta, audience_type: str | None = None) -> RetentionCurve:
    from googleapiclient.discovery import build

    ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    filters = f"video=={meta.video_id}"
    if audience_type:
        filters += f";audienceType=={audience_type}"
    resp = (
        ya.reports()
        .query(
            ids="channel==MINE",
            startDate=meta.published_at[:10],
            endDate=date.today().isoformat(),
            metrics="audienceWatchRatio,relativeRetentionPerformance",
            dimensions="elapsedVideoTimeRatio",
            filters=filters,
        )
        .execute()
    )
    return parse_retention_report(resp, meta.duration_s, meta.video_id)


STATS_METRICS = {
    "views": "views",
    "likes": "likes",
    "comments": "comments",
    "shares": "shares",
    "subscribersGained": "follows",
    "averageViewDuration": "avg_watch_time_s",
    "estimatedMinutesWatched": "total_watch_time_s",
}


def parse_stats_report(resp: dict) -> dict[str, float]:
    """reports.query without dimensions -> canonical stats (minutes -> seconds)."""
    cols = [h["name"] for h in resp.get("columnHeaders", [])]
    rows = resp.get("rows") or []
    if not rows:
        return {}
    out: dict[str, float] = {}
    for col, value in zip(cols, rows[0], strict=False):
        name = STATS_METRICS.get(col)
        if name and value is not None:
            out[name] = float(value) * (60.0 if col == "estimatedMinutesWatched" else 1.0)
    return out


def fetch_stats(creds: Any, meta: YouTubeMeta) -> dict[str, float]:
    from googleapiclient.discovery import build

    ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    resp = (
        ya.reports()
        .query(
            ids="channel==MINE",
            startDate=meta.published_at[:10],
            endDate=date.today().isoformat(),
            metrics=",".join(STATS_METRICS),
            filters=f"video=={meta.video_id}",
        )
        .execute()
    )
    return parse_stats_report(resp)
