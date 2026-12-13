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


def test_unimplemented_sources_exit_cleanly():
    result = runner.invoke(app, ["analyze", "--youtube", "abc"])
    assert result.exit_code == 2
