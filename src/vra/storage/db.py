"""SQLite storage (SPEC 4): one row set per analysis, replaced on every save."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    platform TEXT, external_id TEXT, title TEXT, duration_s REAL, published_at TEXT,
    profile TEXT, file_path TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS curves (
    video_id TEXT, source TEXT, t_s REAL, retention REAL, relative_performance REAL
);
CREATE TABLE IF NOT EXISTS metrics (video_id TEXT, name TEXT, value REAL);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, video_id TEXT, kind TEXT, t_start REAL, t_end REAL,
    loss_pp REAL, slope_ratio REAL
);
CREATE TABLE IF NOT EXISTS diagnoses (
    event_id TEXT, json TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
    cost_usd REAL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS tags (event_id TEXT, tag TEXT);
CREATE INDEX IF NOT EXISTS idx_curves_video ON curves(video_id);
CREATE INDEX IF NOT EXISTS idx_events_video ON events(video_id);
CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def _event_key(video_id: str, event_id: str) -> str:
    return f"{video_id}:{event_id}"


def save_analysis(
    conn: sqlite3.Connection,
    *,
    video: dict,
    curve: dict | None,
    metrics: dict[str, float],
    events: list[dict],
    diagnoses: dict | None,
) -> None:
    """Replace everything stored for `video["id"]`.

    `curve` is the RetentionCurve dump, `events` the Event dumps, `diagnoses` the Diagnoses dump.
    """
    vid = video["id"]
    with conn:
        old = [r[0] for r in conn.execute("SELECT id FROM events WHERE video_id = ?", (vid,))]
        for table, col in (("diagnoses", "event_id"), ("tags", "event_id")):
            conn.executemany(f"DELETE FROM {table} WHERE {col} = ?", [(e,) for e in [*old, f"{vid}:summary"]])
        for table in ("events", "curves", "metrics"):
            conn.execute(f"DELETE FROM {table} WHERE video_id = ?", (vid,))
        conn.execute("DELETE FROM videos WHERE id = ?", (vid,))

        conn.execute(
            "INSERT INTO videos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                vid,
                video.get("platform"),
                video.get("external_id"),
                video.get("title"),
                video.get("duration_s"),
                video.get("published_at"),
                video.get("profile"),
                video.get("file_path"),
                video.get("created_at") or datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        if curve:
            rel = curve.get("relative_performance") or [None] * len(curve["t"])
            conn.executemany(
                "INSERT INTO curves VALUES (?, ?, ?, ?, ?)",
                [
                    (vid, curve.get("source"), t, r, p)
                    for t, r, p in zip(curve["t"], curve["retention"], rel, strict=True)
                ],
            )
        conn.executemany("INSERT INTO metrics VALUES (?, ?, ?)", [(vid, k, v) for k, v in metrics.items()])
        conn.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    _event_key(vid, e["id"]),
                    vid,
                    e["kind"],
                    e["t_start"],
                    e["t_end"],
                    e["loss_pp"],
                    e.get("slope_ratio"),
                )
                for e in events
            ],
        )
        if diagnoses:
            entries = list(diagnoses.get("entries", {}).values())
            if diagnoses.get("summary"):
                entries.append(diagnoses["summary"])
            for entry in entries:
                key = _event_key(vid, entry["event_id"])
                usage = entry.get("usage", {})
                conn.execute(
                    "INSERT INTO diagnoses VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        key,
                        json.dumps(entry.get("result") or {"raw": entry.get("raw")}, ensure_ascii=False),
                        entry.get("model"),
                        usage.get("input_tokens", 0),
                        usage.get("output_tokens", 0),
                        usage.get("cost_usd", 0.0),
                        entry.get("created_at"),
                    ),
                )
                tags = (entry.get("result") or {}).get("tags", [])
                conn.executemany("INSERT INTO tags VALUES (?, ?)", [(key, t) for t in tags])
