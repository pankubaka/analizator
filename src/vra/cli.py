"""Command line interface (Typer)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from vra import __version__
from vra.config import Format, Platform, get_settings

app = typer.Typer(
    name="vra",
    help="Video Retention Analyzer: łączy krzywą retencji z tym, co dzieje się w filmie.",
    no_args_is_help=True,
    add_completion=False,
)
auth_app = typer.Typer(help="Logowanie do API platform (jednorazowe).", no_args_is_help=True)
app.add_typer(auth_app, name="auth")


def _not_yet(what: str, stage: str) -> None:
    typer.secho(
        f"{what}: jeszcze niezaimplementowane ({stage} w SPEC.md).",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=2)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"vra {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Pokaż wersję.")
    ] = False,
) -> None:
    pass


@auth_app.command("youtube")
def auth_youtube() -> None:
    """OAuth YouTube (Analytics + Data API), token zapisywany w ~/.vra/."""
    _not_yet("vra auth youtube", "Etap 2")


@app.command()
def analyze(
    file: Annotated[
        Path | None, typer.Option("--file", "-f", help="Lokalny plik wideo (najlepiej master).")
    ] = None,
    curve_file: Annotated[
        Path | None,
        typer.Option("--curve-file", help="Krzywa retencji z pliku JSON/CSV (tryb offline)."),
    ] = None,
    youtube: Annotated[str | None, typer.Option("--youtube", help="ID filmu YouTube.")] = None,
    facebook: Annotated[
        str | None, typer.Option("--facebook", help="ID wideo na Facebooku.")
    ] = None,
    curve_image: Annotated[
        Path | None, typer.Option("--curve-image", help="Screenshot wykresu retencji (Instagram).")
    ] = None,
    platform: Annotated[
        Platform, typer.Option("--platform", "-p", help="Platforma materiału.")
    ] = Platform.other,
    fmt: Annotated[
        Format | None,
        typer.Option("--format", help="Wymuś profil: video albo reel (domyślnie automatycznie)."),
    ] = None,
    analysis_id: Annotated[
        str | None, typer.Option("--id", help="ID analizy (katalog w data/).")
    ] = None,
    duration: Annotated[
        float | None,
        typer.Option(
            "--duration", help="Długość filmu w s, gdy krzywa ma pozycje względne i brak --file."
        ),
    ] = None,
    skip: Annotated[
        list[str] | None,
        typer.Option(
            "--skip", help="Pomiń krok: frames, scenes, transcript, ocr, audio (można powtarzać)."
        ),
    ] = None,
    force: Annotated[bool, typer.Option("--force", help="Przelicz wszystko mimo cache.")] = False,
) -> None:
    """Analizuj materiał: krzywa + indeks mediów + zdarzenia."""
    if youtube:
        _not_yet("--youtube", "Etap 2")
    if facebook:
        _not_yet("--facebook", "Etap 3")
    if curve_image:
        _not_yet("--curve-image", "Etap 3")
    if file is None and curve_file is None:
        raise typer.BadParameter("Podaj --file i/lub --curve-file.")

    try:
        from vra.pipeline import STEPS, run_offline
    except ImportError as exc:
        typer.secho(
            f"Brak zależności analizatora ({exc.name}). Zainstaluj: uv sync --extra analyzer",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1) from exc

    skip_set = set(skip or [])
    unknown = skip_set - set(STEPS)
    if unknown:
        raise typer.BadParameter(f"Nieznane kroki w --skip: {', '.join(sorted(unknown))}")

    result = run_offline(
        get_settings(),
        video=file,
        curve_file=curve_file,
        platform=platform,
        fmt=fmt,
        analysis_id=analysis_id,
        duration=duration,
        force=force,
        skip=skip_set,
        log=typer.echo,
    )
    det = result.detection
    if det is not None:
        typer.echo("")
        checkpoints = ", ".join(f"{k}: {v:.0%}" for k, v in det.hook.checkpoints.items())
        typer.echo(f"Hook ({det.hook.t_end:g} s): -{det.hook.loss_pp:.1f} p.p. | {checkpoints}")
        typer.echo(f"Średnia retencja: {det.average_retention:.0%}")
        for e in det.events:
            if e.kind in ("hook",):
                continue
            typer.echo(f"  {e.id:<11} {_mmss(e.t_start)}-{_mmss(e.t_end)}  {-e.loss_pp:+.1f} p.p.")
    typer.secho(f"\nGotowe: {result.dir}", fg=typer.colors.GREEN)


def _mmss(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


@app.command()
def report(analysis_id: str) -> None:
    """(Re)generuj raport HTML dla zapisanej analizy."""
    _not_yet("vra report", "Etap 2")


@app.command()
def patterns() -> None:
    """Analiza wzorców ze wszystkich zapisanych materiałów."""
    _not_yet("vra patterns", "Etap 4")


if __name__ == "__main__":
    app()
