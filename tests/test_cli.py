from typer.testing import CliRunner

from vra.cli import app

runner = CliRunner()


def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "analyze" in result.output


def test_analyze_requires_input():
    result = runner.invoke(app, ["analyze"])
    assert result.exit_code != 0


def test_facebook_without_token_explains(monkeypatch):
    from vra.config import get_settings

    monkeypatch.setenv("META_ACCESS_TOKEN", "")
    get_settings.cache_clear()
    try:
        result = runner.invoke(app, ["analyze", "--facebook", "abc"])
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 1
    assert "META_ACCESS_TOKEN" in result.output


def test_youtube_without_token_explains(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    result = runner.invoke(app, ["analyze", "--youtube", "abc"])
    assert result.exit_code == 1
    assert "vra auth youtube" in result.output
