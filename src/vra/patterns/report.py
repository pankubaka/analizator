"""data/patterns.html: the cross-video report."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from vra.analysis.prompts import STYLES, TAG_LABELS
from vra.patterns.aggregate import MIN_VIDEOS, PatternStats, _fmt
from vra.patterns.rules import RulesRecord
from vra.patterns.trend import trend
from vra.report.render import _env

CONF = {"low": "słaba pewność", "medium": "średnia pewność", "high": "wysoka pewność"}
EDIT_NAMES = {"drop": "w oknach spadków", "hold": "w oknach trzymania", "video": "w całych materiałach"}


def _stat(stats: dict[str, float], name: str) -> str:
    from vra.sources.stats import format_value

    return format_value(name, stats[name]) if name in stats else "—"


PLATFORM_LABELS = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook", "tiktok": "TikTok"}


def page_name(platform: str) -> str:
    return f"patterns-{platform}.html"


def render_patterns(
    data_dir: Path,
    stats: PatternStats,
    record: RulesRecord | None,
    *,
    rules_note: str | None = None,
    platform: str = "all",
    platforms: list[str] | None = None,
) -> Path:
    tags = [{**t.model_dump(), "label": TAG_LABELS.get(t.tag, t.tag)} for t in stats.tags]
    hooks = [{**h.model_dump(), "label": TAG_LABELS.get(h.tag, h.tag)} for h in stats.hook_tags]
    usage_note = None
    if record is not None:
        u = record.usage
        cost = "w ramach subskrypcji Claude" if u.cost_usd == 0 else f"${u.cost_usd:.4f}"
        usage_note = f"Reguły: {record.model}, {record.created_at[:16].replace('T', ' ')} UTC, {cost}."
        if record.warning and record.rules is None:
            rules_note = f"Nie udało się wygenerować reguł: {record.warning}"
    html = (
        _env()
        .get_template("patterns.html.j2")
        .render(
            s=stats,
            tags=tags,
            hooks=hooks,
            rules=record.rules if record else None,
            rules_note=rules_note,
            usage_note=usage_note,
            conf=CONF,
            edit_names=EDIT_NAMES,
            min_videos=MIN_VIDEOS,
            hits=[v.title for v in stats.videos if v.hit],
            fmt=_fmt,
            stat=_stat,
            styles=STYLES,
            generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
            platform_label=PLATFORM_LABELS.get(platform, platform),
            trend=trend(stats.videos),
            nav=[(PLATFORM_LABELS.get(p, p), page_name(p), p == platform) for p in platforms or []],
        )
    )
    path = data_dir / page_name(platform)
    path.write_text(html, encoding="utf-8")
    return path
