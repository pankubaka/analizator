import numpy as np
from typer.testing import CliRunner

from conftest import base_decay


def _curve(tmp_path):
    t = np.arange(0, 61, 1.0)
    path = tmp_path / "c.csv"
    path.write_text(
        "t,retention\n" + "\n".join(f"{a},{b:.5f}" for a, b in zip(t, base_decay(t), strict=True))
    )
    return path


def test_index_lists_reports_and_open_command(tmp_path, monkeypatch):
    from vra import cli
    from vra.config import get_settings

    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    monkeypatch.setenv("VRA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VRA_LLM_BACKEND", "api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    get_settings.cache_clear()
    try:
        runner = CliRunner()
        curve = _curve(tmp_path)
        for vid, title in (("a", "Pierwszy film"), ("b", "Rolka <b>")):
            r = runner.invoke(
                cli.app, ["analyze", "--curve-file", str(curve), "--id", vid, "--title", title, "--no-llm"]
            )
            assert r.exit_code == 0, r.output
        assert opened == []  # VRA_OPEN_REPORTS=0 from conftest

        index = tmp_path / "data" / "index.html"
        html = index.read_text()
        assert "2 analizy" in html
        assert 'href="a/report.html"' in html and 'href="b/report.html"' in html
        assert "Rolka &lt;b&gt;" in html  # escaped
        assert "Wszystkie raporty:" in r.output

        r = runner.invoke(cli.app, ["report", "a", "--open"])
        assert r.exit_code == 0, r.output
        assert opened[-1].endswith("/data/a/report.html")

        r = runner.invoke(cli.app, ["open"])
        assert r.exit_code == 0 and opened[-1].endswith("/data/index.html")
        r = runner.invoke(cli.app, ["open", "b"])
        assert r.exit_code == 0 and opened[-1].endswith("/data/b/report.html")
        r = runner.invoke(cli.app, ["open", "nope"])
        assert r.exit_code != 0
    finally:
        get_settings.cache_clear()
