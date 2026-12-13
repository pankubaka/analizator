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
