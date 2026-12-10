"""Cross-video statistics from the SQLite store (SPEC 3.7). Pure SQL + file reads, no network."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from statistics import mean

from pydantic import BaseModel

from vra.analysis.prompts import STYLES, TAG_LABELS

LOSING = ("drop",)  # events where viewers leave
HOLDING = ("spike", "plateau")  # events where viewers stay or come back
MIN_VIDEOS = 5  # below this the patterns are anecdotes, not patterns


class VideoRow(BaseModel):
    id: str
    title: str
    platform: str
    profile: str | None
    duration_s: float
    average_retention: float | None
    retention_3s: float | None
    hook_loss_pp: float | None
    hook_tags: list[str]
    drops: int
    cuts_per_min: float | None
    stats: dict[str, float] = {}  # canonical stats + rates + *_vs_typical
    hit: bool = False
    hit_reason: str | None = None
    style: str | None = None  # SummaryDiagnosis.content_style
    published_at: str | None = None  # ISO date (YouTube API, IG screenshot or stats.txt)


class TagStat(BaseModel):
    tag: str
    in_drops: int
    in_holds: int
    in_hooks: int
    videos: int  # distinct videos where the tag shows up in a drop
    avg_drop_loss_pp: float | None
    drop_share: float  # share of drop events carrying the tag
    hold_share: float  # share of spike/plateau events carrying the tag


class HookTagStat(BaseModel):
    tag: str
    videos: int
    avg_hook_loss_pp: float
    avg_retention_3s: float | None


class EditingStat(BaseModel):
    kind: str  # drop | hold | video
    windows: int
    cuts_per_min: float | None


class GroupStat(BaseModel):
    group: str  # e.g. "platforma: instagram" / "profil: kanal-nintendo"
    videos: int
    average_retention: float | None
    retention_3s: float | None
    hook_loss_pp: float | None


class HitComparison(BaseModel):
    measure: str
    hits: float | None
    others: float | None
    kind: str  # pct | pp | rate | num


class PatternStats(BaseModel):
    hit_compare: list[HitComparison] = []
    videos: list[VideoRow]
    tags: list[TagStat]
    hook_tags: list[HookTagStat]
    editing: list[EditingStat]
    groups: list[GroupStat]
    drop_events: int
    hold_events: int

    @property
    def enough_data(self) -> bool:
        return len(self.videos) >= MIN_VIDEOS


def _avg(values) -> float | None:
    vals = [v for v in values if v is not None]
    return round(mean(vals), 4) if vals else None


def _scenes(data_dir: Path, video_id: str) -> list[float] | None:
    path = data_dir / video_id / "scenes.json"
    try:
        return [float(c) for c in json.loads(path.read_text(encoding="utf-8"))["cuts"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _style_override(data_dir: Path, video_id: str) -> str | None:
    path = data_dir / video_id / "style.txt"
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _cut_rate(cuts: list[float], start: float, end: float) -> float | None:
    span = end - start
    if span <= 0:
        return None
    return sum(1 for c in cuts if start <= c < end) / span * 60


HIT_VIEWS_RATIO = 1.5  # views >= 1.5 x the platform median


def _video_stats(m: dict[str, float]) -> dict[str, float]:
    from vra.sources.stats import VS_SUFFIX, normalize, with_rates

    base = {k: v for k, v in m.items() if k not in ("average_retention", "hook_loss_pp")}
    base = {k: v for k, v in base.items() if not k.startswith("retention_")}
    out = with_rates(normalize(base))
    out.update({k: v for k, v in m.items() if k.endswith(VS_SUFFIX)})
    if m.get("hit"):
        out["hit"] = 1.0
    return out


def _mark_hits(rows: list[VideoRow]) -> None:
    """A hit: declared by the creator (`hit: tak` in stats.txt) or ≥1.5x the platform's median views.

    The platform's "higher/lower than usual" arrows are passed to the model as context only: they
    compare engagement per view, not reach, so a small reel can look "better than usual" everywhere.
    """
    from statistics import median

    by_platform: dict[str, list[VideoRow]] = defaultdict(list)
    for r in rows:
        if r.stats.get("views"):
            by_platform[r.platform].append(r)
    for r in rows:
        if r.stats.get("hit"):
            r.hit, r.hit_reason = True, "oznaczony jako hit"
            continue
        peers = by_platform.get(r.platform, [])
        if len(peers) >= 3 and r.stats.get("views"):
            med = median(p.stats["views"] for p in peers)
            if med and r.stats["views"] >= HIT_VIEWS_RATIO * med:
                r.hit = True
                r.hit_reason = f"{r.stats['views'] / med:.1f}× mediana wyświetleń na {r.platform}"
                continue


def _compare_hits(rows: list[VideoRow]) -> list[HitComparison]:
    hits = [r for r in rows if r.hit]
    others = [r for r in rows if not r.hit]
    if not hits or not others:
        return []
    measures = [
        ("średnia retencja", lambda r: r.average_retention, "pct"),
        ("retencja po 3 s", lambda r: r.retention_3s, "pct"),
        ("strata w hooku", lambda r: r.hook_loss_pp, "pp"),
        ("cięcia na minutę", lambda r: r.cuts_per_min, "num"),
        ("spadki na materiał", lambda r: float(r.drops), "num"),
        ("współczynnik pominięć", lambda r: r.stats.get("skip_rate"), "rate"),
        ("udostępnienia / wyśw.", lambda r: r.stats.get("shares_rate"), "rate"),
        ("reposty / wyśw.", lambda r: r.stats.get("reposts_rate"), "rate"),
        ("udostępnienia", lambda r: r.stats.get("shares"), "num"),
        ("reposty", lambda r: r.stats.get("reposts"), "num"),
        ("polubienia / wyśw.", lambda r: r.stats.get("likes_rate"), "rate"),
        ("zapisania / wyśw.", lambda r: r.stats.get("saves_rate"), "rate"),
    ]
    out = []
    for name, get, kind in measures:
        h, o = _avg(get(r) for r in hits), _avg(get(r) for r in others)
        if h is not None or o is not None:
            out.append(HitComparison(measure=name, hits=h, others=o, kind=kind))
    return out


def collect(conn: sqlite3.Connection, data_dir: Path, platform: str | None = None) -> PatternStats:
    videos = conn.execute(
        "SELECT id, COALESCE(title, id), COALESCE(platform, 'other'), profile, COALESCE(duration_s, 0), "
        "published_at FROM videos ORDER BY created_at"
    ).fetchall()
    if platform is not None:  # platforms have different audiences: never mix them
        videos = [v for v in videos if v[2] == platform]
    keep_ids = {v[0] for v in videos}
    metrics: dict[str, dict[str, float]] = defaultdict(dict)
    for vid, name, value in conn.execute("SELECT video_id, name, value FROM metrics"):
        metrics[vid][name] = value
    events = [
        e
        for e in conn.execute("SELECT id, video_id, kind, t_start, t_end, loss_pp FROM events")
        if e[1] in keep_ids
    ]
    styles: dict[str, str] = {}
    for event_id, raw in conn.execute("SELECT event_id, json FROM diagnoses WHERE event_id LIKE '%:summary'"):
        try:
            style = json.loads(raw).get("content_style")
        except ValueError:
            style = None
        if style:
            styles[event_id.rsplit(":", 1)[0]] = style
    tags: dict[str, set[str]] = defaultdict(set)
    for event_id, tag in conn.execute("SELECT event_id, tag FROM tags"):
        tags[event_id].add(tag)

    by_video: dict[str, list[tuple]] = defaultdict(list)
    for ev in events:
        by_video[ev[1]].append(ev)

    rows: list[VideoRow] = []
    edit_windows: dict[str, list[float]] = {"drop": [], "hold": [], "video": []}
    for vid, title, platform, profile, duration, published in videos:
        m = metrics.get(vid, {})
        evs = by_video.get(vid, [])
        cuts = _scenes(data_dir, vid)
        video_rate = _cut_rate(cuts, 0, duration) if cuts is not None else None
        if video_rate is not None:
            edit_windows["video"].append(video_rate)
            for _, _, kind, t0, t1, _ in evs:
                key = "drop" if kind in LOSING else "hold" if kind in HOLDING else None
                rate = _cut_rate(cuts, t0, t1) if key else None
                if rate is not None:
                    edit_windows[key].append(rate)
        rows.append(
            VideoRow(
                id=vid,
                title=title,
                platform=platform,
                profile=profile,
                duration_s=duration,
                average_retention=m.get("average_retention"),
                retention_3s=m.get("retention_3s"),
                hook_loss_pp=m.get("hook_loss_pp"),
                hook_tags=sorted(tags.get(f"{vid}:hook", set())),
                drops=sum(1 for e in evs if e[2] in LOSING),
                cuts_per_min=round(video_rate, 2) if video_rate is not None else None,
                stats=_video_stats(m),
                style=_style_override(data_dir, vid) or styles.get(vid),
                published_at=(published or "")[:10] or None,
            )
        )
    _mark_hits(rows)

    drops = [e for e in events if e[2] in LOSING]
    holds = [e for e in events if e[2] in HOLDING]
    hooks = [e for e in events if e[2] == "hook"]
    all_tags = sorted({t for ts in tags.values() for t in ts})
    tag_stats = []
    for tag in all_tags:
        d = [e for e in drops if tag in tags.get(e[0], ())]
        h = [e for e in holds if tag in tags.get(e[0], ())]
        k = [e for e in hooks if tag in tags.get(e[0], ())]
        tag_stats.append(
            TagStat(
                tag=tag,
                in_drops=len(d),
                in_holds=len(h),
                in_hooks=len(k),
                videos=len({e[1] for e in d}),
                avg_drop_loss_pp=_avg(e[5] for e in d),
                drop_share=round(len(d) / len(drops), 3) if drops else 0.0,
                hold_share=round(len(h) / len(holds), 3) if holds else 0.0,
            )
        )
    tag_stats.sort(key=lambda s: (-s.in_drops, -(s.avg_drop_loss_pp or 0), s.tag))

    hook_groups: dict[str, list[VideoRow]] = defaultdict(list)
    for r in rows:
        for t in r.hook_tags:
            hook_groups[t].append(r)
    hook_stats = [
        HookTagStat(
            tag=t,
            videos=len(rs),
            avg_hook_loss_pp=_avg(r.hook_loss_pp for r in rs) or 0.0,
            avg_retention_3s=_avg(r.retention_3s for r in rs),
        )
        for t, rs in hook_groups.items()
    ]
    hook_stats.sort(key=lambda s: (s.avg_hook_loss_pp, s.tag))

    editing = [EditingStat(kind=k, windows=len(v), cuts_per_min=_avg(v)) for k, v in edit_windows.items()]

    groups: list[GroupStat] = []
    for label, key in (("platforma", "platform"), ("styl", "style"), ("profil", "profile")):
        buckets: dict[str, list[VideoRow]] = defaultdict(list)
        for r in rows:
            value = getattr(r, key)
            if value:
                buckets[value].append(r)
        for value, rs in sorted(buckets.items()):
            groups.append(
                GroupStat(
                    group=f"{label}: {STYLES.get(value, value) if key == 'style' else value}",
                    videos=len(rs),
                    average_retention=_avg(r.average_retention for r in rs),
                    retention_3s=_avg(r.retention_3s for r in rs),
                    hook_loss_pp=_avg(r.hook_loss_pp for r in rs),
                )
            )

    return PatternStats(
        hit_compare=_compare_hits(rows),
        videos=rows,
        tags=tag_stats,
        hook_tags=hook_stats,
        editing=editing,
        groups=groups,
        drop_events=len(drops),
        hold_events=len(holds),
    )


def stats_text(stats: PatternStats, top: int = 15) -> str:
    """Compact Polish summary of the stats for the LLM."""

    def pct(v: float | None) -> str:
        return "—" if v is None else f"{v * 100:.0f}%"

    def name(tag: str) -> str:
        return f"{TAG_LABELS.get(tag, tag)} ({tag})"

    lines = [
        f"Materiałów: {len(stats.videos)}; spadków: {stats.drop_events}; "
        f"momentów, gdzie widzowie zostają albo wracają (wzrost/plateau): {stats.hold_events}.",
        "",
        "Materiały (platforma, długość, średnia retencja, retencja po 3 s, strata w hooku, "
        "cięcia/min, tagi hooka):",
    ]
    from vra.sources.stats import describe

    for v in stats.videos:
        lines.append(
            f"- {'[HIT] ' if v.hit else ''}{v.title} [{v.platform}, "
            f"styl: {STYLES.get(v.style or '', v.style or '—')}, {v.duration_s:.0f} s]: "
            f"{pct(v.average_retention)}, {pct(v.retention_3s)}, hook -{v.hook_loss_pp or 0:.1f} pp, "
            f"{'—' if v.cuts_per_min is None else f'{v.cuts_per_min:.1f}'} cięć/min, "
            f"hook: {', '.join(TAG_LABELS.get(x, x) for x in v.hook_tags) or '—'}"
        )
        if v.stats:
            lines.append(f"  statystyki: {describe(v.stats) or '—'}")
        if v.hit_reason:
            lines.append(f"  hit, bo: {v.hit_reason}")
    if stats.hit_compare:
        n_hits = sum(1 for v in stats.videos if v.hit)
        lines += ["", f"Hity ({n_hits}) vs reszta ({len(stats.videos) - n_hits}), średnio:"]
        for c in stats.hit_compare:
            lines.append(f"- {c.measure}: {_fmt(c.hits, c.kind)} vs {_fmt(c.others, c.kind)}")
    lines += ["", "Tagi (w spadkach / w momentach trzymania / w hookach; średnia strata w spadkach):"]
    for t in stats.tags[:top]:
        loss = "—" if t.avg_drop_loss_pp is None else f"-{t.avg_drop_loss_pp:.1f} pp"
        lines.append(
            f"- {name(t.tag)}: {t.in_drops} ({pct(t.drop_share)} spadków, {t.videos} mat.) / "
            f"{t.in_holds} ({pct(t.hold_share)}) / {t.in_hooks}; {loss}"
        )
    if stats.hook_tags:
        lines += ["", "Typ hooka → średnia strata w hooku, retencja po 3 s:"]
        for h in stats.hook_tags:
            lines.append(
                f"- {name(h.tag)} ({h.videos} mat.): -{h.avg_hook_loss_pp:.1f} pp, {pct(h.avg_retention_3s)}"
            )
    lines += ["", "Montaż (średnio cięć na minutę):"]
    names = {"drop": "w oknach spadków", "hold": "w oknach trzymania", "video": "w całych materiałach"}
    for e in stats.editing:
        rate = "—" if e.cuts_per_min is None else f"{e.cuts_per_min:.1f}"
        lines.append(f"- {names[e.kind]}: {rate} ({e.windows} okien)")
    if stats.groups:
        lines += ["", "Grupy (średnia retencja, po 3 s, strata w hooku):"]
        for g in stats.groups:
            lines.append(
                f"- {g.group} ({g.videos} mat.): {pct(g.average_retention)}, {pct(g.retention_3s)}, "
                f"-{g.hook_loss_pp or 0:.1f} pp"
            )
    return "\n".join(lines)


def _fmt(value: float | None, kind: str) -> str:
    if value is None:
        return "—"
    if kind == "pct":
        return f"{value * 100:.0f}%"
    if kind == "rate":
        return f"{value * 100:.1f}%"
    if kind == "pp":
        return f"-{value:.1f} pp"
    return f"{value:.1f}"
