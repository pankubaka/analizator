import typer
import uvicorn

from studio.config import settings

app = typer.Typer(
    help="Studio: tracker filmów, backlog, research i scenariusze.", no_args_is_help=True
)


@app.command()
def serve(
    host: str = settings.host,
    port: int = settings.port,
    share: bool = typer.Option(
        False, help="Nasłuchuj na wszystkich interfejsach (telefon w Wi-Fi / Tailscale)."
    ),
    reload: bool = typer.Option(False, help="Przeładowuj przy zmianach kodu (dev)."),
) -> None:
    """Uruchom aplikację lokalnie w przeglądarce."""
    if share:
        host = "0.0.0.0"
    typer.echo(f"Studio: http://{host}:{port}  (baza: {settings.db_path})")
    uvicorn.run("studio.web.app:app", host=host, port=port, reload=reload)


@app.command()
def version() -> None:
    """Pokaż wersję."""
    from studio import __version__

    typer.echo(__version__)


service_app = typer.Typer(
    help="Studio jako usługa w tle na macOS (startuje po zalogowaniu, telefon przez Tailscale).",
    no_args_is_help=True,
)
app.add_typer(service_app, name="service")


def _require_macos() -> None:
    import sys

    if sys.platform != "darwin":
        typer.echo("Usługa w tle działa tylko na macOS (launchd).", err=True)
        raise typer.Exit(1)


@service_app.command("install")
def service_install(port: int = settings.port) -> None:
    """Zainstaluj i uruchom Studio w tle (z --share). Uruchom w folderze projektu."""
    from pathlib import Path

    from studio import service

    _require_macos()
    project = Path.cwd()
    if not (project / "pyproject.toml").exists():
        typer.echo("Uruchom to polecenie w folderze projektu (tam, gdzie jest .env).", err=True)
        raise typer.Exit(1)
    target = service.install(project, port)
    typer.echo(f"Gotowe. Studio działa w tle: http://localhost:{port}")
    typer.echo(f"Na telefonie: http://<nazwa-maca-w-tailscale>:{port}")
    typer.echo(f"Plik usługi: {target}")
    typer.echo(f"Logi: {service.log_path()}")


@service_app.command("uninstall")
def service_uninstall() -> None:
    """Zatrzymaj i usuń usługę w tle."""
    from studio import service

    _require_macos()
    removed = service.uninstall()
    typer.echo("Usługa usunięta." if removed else "Usługa nie była zainstalowana.")


@service_app.command("restart")
def service_restart() -> None:
    """Uruchom ponownie (np. po git pull, żeby wczytać nową wersję)."""
    from studio import service

    _require_macos()
    ok = service.restart()
    typer.echo("Uruchomiono ponownie." if ok else "Usługa nie jest zainstalowana.")
    if not ok:
        raise typer.Exit(1)


@service_app.command("status")
def service_status() -> None:
    """Sprawdź, czy Studio działa w tle."""
    from studio import service

    _require_macos()
    if service.is_running():
        typer.echo(f"Działa. Logi: {service.log_path()}")
    else:
        typer.echo("Nie działa. Zainstaluj: uv run studio service install")
        raise typer.Exit(1)
