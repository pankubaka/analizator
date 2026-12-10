import json
from types import SimpleNamespace

from typer.testing import CliRunner

from vra.patterns import aggregate, rules
from vra.patterns.report import render_patterns
from vra.storage import db


def _entry(event_id, tags):
    return {"event_id": event_id, "result": {"tags": tags}, "model": "m", "usage": {}, "created_at": "x"}


def _save(conn, data_dir, vid, platform, *, hook_tags, drops, holds, cuts, avg, r3, hook_loss):
    """drops/holds: list of (t0, t1, loss_pp, tags)."""
    events = [{"id": "hook", "kind": "hook", "t_start": 0, "t_end": 3, "loss_pp": hook_loss}]
    entries = {"hook": _entry("hook", hook_tags)}
    for i, (t0, t1, loss, tags) in enumerate(drops, 1):
        events.append({"id": f"drop_{i:02d}", "kind": "drop", "t_start": t0, "t_end": t1, "loss_pp": loss})
        entries[f"drop_{i:02d}"] = _entry(f"drop_{i:02d}", tags)
    for i, (t0, t1, loss, tags) in enumerate(holds, 1):
        events.append({"id": f"spike_{i:02d}", "kind": "spike", "t_start": t0, "t_end": t1, "loss_pp": loss})
        entries[f"spike_{i:02d}"] = _entry(f"spike_{i:02d}", tags)
    db.save_analysis(
        conn,
        video={"id": vid, "platform": platform, "title": vid.upper(), "duration_s": 60.0, "created_at": vid},
        curve=None,
        metrics={"average_retention": avg, "retention_3s": r3, "hook_loss_pp": hook_loss},
        events=events,
        diagnoses={"entries": entries, "summary": None},
    )
    (data_dir / vid).mkdir(parents=True, exist_ok=True)
    (data_dir / vid / "scenes.json").write_text(json.dumps({"cuts": cuts}))


def _db(tmp_path):
    data = tmp_path / "data"
    conn = db.connect(data / "vra.sqlite")
    _save(
        conn,
        data,
        "a",
        "youtube",
        hook_tags=["talking_head"],
        drops=[(10, 20, 8.0, ["static_shot", "cta_engagement"])],
        holds=[(30, 40, -2.0, ["gameplay", "visual_change"])],
        cuts=[31, 33, 35, 37, 50],
        avg=0.4,
        r3=0.8,
        hook_loss=20.0,
    )
    _save(
        conn,
        data,
        "b",
        "instagram",
        hook_tags=["on_screen_text"],
        drops=[(5, 10, 4.0, ["static_shot"])],
        holds=[],
        cuts=[2, 40],
        avg=0.6,
        r3=0.7,
        hook_loss=10.0,
    )
    return conn, data


def test_collect_stats(tmp_path):
    conn, data = _db(tmp_path)
    s = aggregate.collect(conn, data)
    assert [v.id for v in s.videos] == ["a", "b"] and not s.enough_data
    assert s.drop_events == 2 and s.hold_events == 1
    static = next(t for t in s.tags if t.tag == "static_shot")
    assert (static.in_drops, static.videos, static.drop_share, static.avg_drop_loss_pp) == (2, 2, 1.0, 6.0)
    gameplay = next(t for t in s.tags if t.tag == "gameplay")
    assert gameplay.in_drops == 0 and gameplay.hold_share == 1.0
    assert s.tags[0].tag == "static_shot"  # most frequent in drops first
    edit = {e.kind: e for e in s.editing}
    assert edit["drop"].cuts_per_min == 0 and edit["hold"].cuts_per_min == 24.0
    hooks = {h.tag: h for h in s.hook_tags}
    assert hooks["on_screen_text"].avg_hook_loss_pp == 10.0
    assert {g.group for g in s.groups} == {"platforma: instagram", "platforma: youtube"}
    text = aggregate.stats_text(s)
    assert "długie ujęcie bez cięć (static_shot): 2" in text


class FakeRulesClient:
    def __init__(self):
        self.calls = 0
        self.beta = SimpleNamespace(messages=self)

    def parse(self, **kw):
        self.calls += 1
        inst = rules.PatternRules(
            headline="Długie ujęcia gubią widzów",
            rules=[
                rules.Rule(rule="Tnij co 5 s", why="2/2 materiały", applies_to="wszystko", confidence="low")
            ],
            caveats=["Tylko 2 materiały"],
        )
        usage = SimpleNamespace(
            input_tokens=100, output_tokens=50, cache_read_input_tokens=0, cache_creation_input_tokens=0
        )
        text = SimpleNamespace(type="text", text=inst.model_dump_json())
        return SimpleNamespace(
            parsed_output=inst, content=[text], usage=usage, stop_reason="end_turn", model="m"
        )


def test_rules_cached_until_stats_change(tmp_path):
    conn, data = _db(tmp_path)
    s = aggregate.collect(conn, data)
    assert "najwyżej 3 reguły" in rules.build_prompt(s)
    client = FakeRulesClient()
    cache = data / "patterns.json"
    rec, cached = rules.generate(client, s, model="m", cache=cache)
    assert not cached and rec.rules.headline.startswith("Długie")
    _, cached = rules.generate(client, s, model="m", cache=cache)
    assert cached and client.calls == 1
    _save(
        conn, data, "c", "youtube", hook_tags=[], drops=[], holds=[], cuts=[], avg=0.5, r3=0.9, hook_loss=5.0
    )
    _, cached = rules.generate(client, aggregate.collect(conn, data), model="m", cache=cache)
    assert not cached and client.calls == 2

    html = render_patterns(data, aggregate.collect(conn, data), rules.load(cache)).read_text()
    assert "Tnij co 5 s" in html and "długie ujęcie bez cięć" in html
    assert 'href="a/report.html"' in html and "wczesne sygnały" in html


def test_cli_patterns_without_llm(tmp_path, monkeypatch):
    from vra import cli
    from vra.config import get_settings

    conn, data = _db(tmp_path)
    conn.close()
    (data / "a" / "report.html").write_text("x")
    (data / "a" / "analysis.json").write_text(json.dumps({"id": "a", "title": "A"}))
    monkeypatch.setenv("VRA_DATA_DIR", str(data))
    get_settings.cache_clear()
    try:
        r = CliRunner().invoke(cli.app, ["patterns", "--no-llm", "--show"])
        assert r.exit_code == 0, r.output
        assert "Tagi" in r.output
        pages = sorted(x.name for x in data.glob("patterns-*.html"))
        assert pages and not (data / "patterns.html").exists()
        assert f'href="{pages[0]}"' in (data / "index.html").read_text()
    finally:
        get_settings.cache_clear()


def test_cli_patterns_empty(tmp_path, monkeypatch):
    from vra import cli
    from vra.config import get_settings

    monkeypatch.setenv("VRA_DATA_DIR", str(tmp_path / "none"))
    get_settings.cache_clear()
    try:
        r = CliRunner().invoke(cli.app, ["patterns", "--no-llm"])
        assert r.exit_code == 1 and "Brak zapisanych analiz" in r.output
    finally:
        get_settings.cache_clear()


def test_hits_by_views_and_flag(tmp_path):
    from vra.patterns.aggregate import VideoRow, _compare_hits, _mark_hits

    def row(vid, views=None, hit=False, skip=None):
        stats = {}
        if views:
            stats["views"] = views
        if hit:
            stats["hit"] = 1.0
        if skip is not None:
            stats["skip_rate"] = skip
            stats["skip_rate_vs_typical"] = -1.0
        return VideoRow(
            id=vid, title=vid, platform="instagram", profile=None, duration_s=10, average_retention=0.5,
            retention_3s=0.7, hook_loss_pp=10, hook_tags=[], drops=1, cuts_per_min=5, stats=stats,
        )  # fmt: skip

    rows = [row("a", 1000, skip=0.4), row("b", 1200), row("c", 5000), row("d", hit=True), row("e")]
    _mark_hits(rows)
    assert [r.id for r in rows if r.hit] == ["c", "d"]
    assert "mediana" in rows[2].hit_reason and rows[3].hit_reason == "oznaczony jako hit"
    assert not rows[0].hit  # "better than usual" arrows alone do not make a hit
    compare = {c.measure: c for c in _compare_hits(rows)}
    assert compare["średnia retencja"].hits == 0.5 and compare["współczynnik pominięć"].others == 0.4


def test_stats_file_hit_flag(tmp_path):
    from vra.sources.stats import parse_stats_file

    f = tmp_path / "stats.txt"
    f.write_text("hit: tak\nwyświetlenia: 250 tys.\n")
    assert parse_stats_file(f) == {"views": 250_000, "hit": 1.0}


def test_trend_geometry():
    from vra.patterns.aggregate import VideoRow
    from vra.patterns.trend import trend

    def row(i, day, avg):
        return VideoRow(
            id=str(i), title=f"v{i}", platform="instagram", profile=None, duration_s=10,
            average_retention=avg, retention_3s=avg + 0.1, hook_loss_pp=None, hook_tags=[], drops=0,
            cuts_per_min=None, published_at=day,
        )  # fmt: skip

    assert not trend([row(1, "2026-11-01", 0.5), row(2, None, 0.6)])["ready"]
    t = trend([row(2, "2026-11-20", 0.6), row(1, "2026-11-01", 0.5), row(3, None, 0.4)])
    assert t["ready"] and t["n"] == 2 and round(t["change_pp"], 1) == 10.0
    assert t["undated"] == ["v3"] and [c["title"] for c in t["columns"]] == ["v1", "v2"]
    assert t["series"][0]["path"].startswith("M")
