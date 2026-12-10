"""data/index.html: one page listing every saved analysis, newest first."""

from __future__ import annotations

import json
from pathlib import Path

from vra.report.render import _env

PLATFORM_LABELS = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook"}


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def collect(data_dir: Path) -> list[dict]:
    rows = []
    for manifest_path in sorted(data_dir.glob("*/analysis.json")):
        out = manifest_path.parent
        m = _read(manifest_path)
        if not m or not (out / "report.html").exists():
            continue
        events = _read(out / "events.json") or {}
        diag = _read(out / "diagnoses.json") or {}
        summary = (diag.get("summary") or {}).get("result") or {}
        checkpoints = (events.get("hook") or {}).get("checkpoints") or {}
        rows.append(
            {
                "id": m.get("id", out.name),
                "title": m.get("title") or m.get("id", out.name),
                "platform": PLATFORM_LABELS.get(m.get("platform", ""), m.get("platform", "")),
                "format": m.get("format", ""),
                "duration": m.get("duration") or 0,
                "created_at": (m.get("created_at") or "")[:10],
                "sort_key": m.get("created_at") or "",
                "avg": events.get("average_retention"),
                "hook": checkpoints.get("3s"),
                "drops": sum(1 for e in events.get("events", []) if e.get("kind") == "drop"),
                "headline": summary.get("headline"),
                "href": f"{out.name}/report.html",
            }
        )
    rows.sort(key=lambda r: r["sort_key"], reverse=True)
    return rows


def build_index(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    html = (
        _env()
        .get_template("index.html.j2")
        .render(rows=collect(data_dir), patterns=(data_dir / "patterns.html").exists())
    )
    path = data_dir / "index.html"
    path.write_text(html, encoding="utf-8")
    return path
