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


def _key_stats(metrics: dict) -> list[str]:
    from vra.sources.stats import normalize, rows, with_rates

    keep = ("views", "skip_rate", "shares", "reposts", "saves", "shares_rate", "reposts_rate")
    return [f"{r['label']} {r['value']}" for r in rows(with_rates(normalize(metrics))) if r["name"] in keep]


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
                "stats": _key_stats(m.get("metrics") or {}),
                "href": f"{out.name}/report.html",
                "thumb": f"{out.name}/thumb.jpg" if (out / "thumb.jpg").exists() else None,
            }
        )
    rows.sort(key=lambda r: r["sort_key"], reverse=True)
    return rows


def build_index(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    from vra.patterns.report import PLATFORM_LABELS, page_name

    rows = collect(data_dir)
    patterns = [
        (PLATFORM_LABELS.get(key, key), page_name(key))
        for key in sorted(PLATFORM_LABELS, key=lambda k: (k != "youtube", k))
        if (data_dir / page_name(key)).exists()
    ]
    html = (
        _env()
        .get_template("index.html.j2")
        .render(rows=rows, patterns=patterns, platforms=sorted({r["platform"] for r in rows}))
    )
    path = data_dir / "index.html"
    path.write_text(html, encoding="utf-8")
    return path
