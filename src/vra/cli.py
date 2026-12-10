"""Command line interface (Typer)."""

from __future__ import annotations

import os
import shutil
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
    typer.secho(f"{what}: jeszcze niezaimplementowane ({stage} w SPEC.md).", fg=typer.colors.YELLOW, err=True)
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
    from vra.sources.youtube import YouTubeAuthError, authorize

    settings = get_settings()
    try:
        path = authorize(settings.google_client_secrets, settings.vra_home)
    except YouTubeAuthError as e:
        typer.secho(str(e), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from e
    typer.secho(f"Zalogowano. Token zapisany w {path}", fg=typer.colors.GREEN)


def _has_anthropic_credentials(api_key: str) -> bool:
    if api_key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return Path("~/.config/anthropic").expanduser().exists()  # `ant auth login` profile


def _load_profile(settings, name: str | None) -> dict | None:
    if not name:
        return None
    import yaml

    path = Path(name)
    if not path.exists():
        path = settings.profiles_dir / f"{name}.yaml"
    if not path.exists():
        raise typer.BadParameter(f"Nie ma profilu {name} (szukano w {settings.profiles_dir}).")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@app.command()
def analyze(
    file: Annotated[
        Path | None, typer.Option("--file", "-f", help="Lokalny plik wideo (najlepiej master).")
    ] = None,
    curve_file: Annotated[
        Path | None,
        typer.Option("--curve-file", help="Krzywa retencji z pliku JSON/CSV (np. Wszystkie.csv ze Studio)."),
    ] = None,
    youtube: Annotated[
        str | None, typer.Option("--youtube", help="ID filmu YouTube (krzywa i metadane z API).")
    ] = None,
    facebook: Annotated[str | None, typer.Option("--facebook", help="ID wideo na Facebooku.")] = None,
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
    analysis_id: Annotated[str | None, typer.Option("--id", help="ID analizy (katalog w data/).")] = None,
    title: Annotated[str | None, typer.Option("--title", help="Tytuł materiału (bez API).")] = None,
    profile: Annotated[
        str | None, typer.Option("--profile", help="Profil kanału: nazwa z config/profiles/ albo ścieżka.")
    ] = None,
    duration: Annotated[
        float | None,
        typer.Option("--duration", help="Długość filmu w s, gdy krzywa ma pozycje względne i brak --file."),
    ] = None,
    skip: Annotated[
        list[str] | None,
        typer.Option("--skip", help="Pomiń krok: frames, scenes, transcript, ocr, audio (można powtarzać)."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Zbuduj paczki i pokaż szacunkowy koszt, bez wywołań modelu.")
    ] = False,
    no_llm: Annotated[bool, typer.Option("--no-llm", help="Bez diagnoz AI (sam raport z danymi).")] = False,
    force: Annotated[bool, typer.Option("--force", help="Przelicz wszystko mimo cache.")] = False,
) -> None:
    """Analizuj materiał: krzywa + indeks mediów + zdarzenia + diagnoza AI + raport HTML."""
    if facebook:
        _not_yet("--facebook", "Etap 3")
    if curve_image:
        _not_yet("--curve-image", "Etap 3")
    if file is None and curve_file is None and youtube is None:
        raise typer.BadParameter("Podaj --file, --curve-file i/lub --youtube.")

    from vra.pipeline import STEPS, run_offline

    settings = get_settings()
    skip_set = set(skip or [])
    unknown = skip_set - set(STEPS)
    if unknown:
        raise typer.BadParameter(f"Nieznane kroki w --skip: {', '.join(sorted(unknown))}")
    profile_dict = _load_profile(settings, profile)

    curve = None
    published_at = None
    if youtube:
        from vra.sources import youtube as yt

        platform = Platform.youtube
        try:
            creds = yt.load_credentials(settings.vra_home)
            meta = yt.fetch_metadata(creds, youtube)
            title = title or meta.title
            published_at = meta.published_at
            if curve_file is None:
                curve = yt.fetch_curve(creds, meta)
                typer.echo(f"YouTube: „{meta.title}”, krzywa {len(curve.t)} punktów")
        except yt.YouTubeAuthError as e:
            if curve_file is None:
                typer.secho(str(e), fg=typer.colors.RED, err=True)
                raise typer.Exit(code=1) from e
            typer.secho(f"{e} Używam krzywej z pliku, bez metadanych.", fg=typer.colors.YELLOW, err=True)
        except ValueError as e:
            typer.secho(str(e), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from e

    result = run_offline(
        settings,
        video=file,
        curve_file=curve_file,
        curve=curve,
        platform=platform,
        fmt=fmt,
        analysis_id=analysis_id or youtube,
        duration=duration,
        force=force,
        skip=skip_set,
        title=title,
        external_id=youtube,
        published_at=published_at,
        profile_name=profile_dict.get("name", profile) if profile_dict else None,
        log=typer.echo,
    )
    det = result.detection
    if det is None:
        typer.secho(
            f"\nGotowe (bez krzywej, więc bez zdarzeń i raportu): {result.dir}", fg=typer.colors.GREEN
        )
        return

    typer.echo("")
    checkpoints = ", ".join(f"{k}: {v:.0%}" for k, v in det.hook.checkpoints.items())
    typer.echo(f"Hook ({det.hook.t_end:g} s): -{det.hook.loss_pp:.1f} p.p. | {checkpoints}")
    typer.echo(f"Średnia retencja: {det.average_retention:.0%}")
    for e in det.events:
        if e.kind == "hook":
            continue
        typer.echo(f"  {e.id:<11} {_mmss(e.t_start)}-{_mmss(e.t_end)}  {-e.loss_pp:+.1f} p.p.")

    diagnoses = _diagnose(settings, result, profile_dict, dry_run=dry_run, no_llm=no_llm, force=force)
    _finish(settings, result.dir, diagnoses)


def _diagnose(settings, result, profile_dict, *, dry_run: bool, no_llm: bool, force: bool):
    from vra.analysis import diagnose, llm
    from vra.analysis.context import Artefacts, VideoMeta
    from vra.config import PROFILES

    out = result.dir
    m = result.manifest
    art = Artefacts.load(out)
    meta = VideoMeta(
        title=m.title,
        platform=m.platform.value,
        format=m.format.value,
        duration=m.duration,
        profile=profile_dict,
    )
    profile = PROFILES[m.format]
    existing = diagnose.load_diagnoses(out, settings.model)
    if no_llm:
        return existing if existing.entries else None

    cached_ids = set() if force else {k for k, v in existing.entries.items() if v.result is not None}
    p = diagnose.plan(out, art, meta, profile, settings.model, cached_ids)
    typer.echo("")
    if p.items:
        frames = sum(i[1] for i in p.items)
        typer.echo(
            f"Diagnoza AI ({settings.model}, effort {settings.effort}): "
            f"{len(p.items)} zdarzeń + podsumowanie, "
            f"{frames} klatek, ~{p.est_input_tokens:,} tok. wejścia"
            + (
                " → w ramach subskrypcji Claude (claude -p)"
                if settings.llm_backend == "claude-code"
                else f" → szacunkowo ${p.est_cost_usd:.2f} (API)"
            )
        )
    if dry_run:
        for eid, n, tok in p.items:
            typer.echo(f"  {eid:<11} {n:>2} klatek  ~{tok:,} tok.")
        typer.echo("--dry-run: bez wywołań modelu.")
        return existing if existing.entries else None
    if settings.llm_backend == "claude-code":
        if shutil.which(settings.claude_bin) is None:
            typer.secho(
                f"Nie znaleziono `{settings.claude_bin}` (Claude Code), pomijam diagnozę AI.",
                fg=typer.colors.YELLOW,
                err=True,
            )
            return existing if existing.entries else None
        client, workers = llm.ClaudeCodeClient(settings.claude_bin), 3
    elif not _has_anthropic_credentials(settings.anthropic_api_key):
        typer.secho(
            "Brak ANTHROPIC_API_KEY w .env, pomijam diagnozę AI (raport powstanie bez niej).",
            fg=typer.colors.YELLOW,
            err=True,
        )
        return existing if existing.entries else None
    else:
        client, workers = llm.make_client(settings.anthropic_api_key), 4
    try:
        return diagnose.run_diagnosis(
            out,
            art,
            meta,
            profile,
            model=settings.model,
            effort=settings.effort,
            client=client,
            force=force,
            workers=workers,
            log=typer.echo,
        )
    except llm.LLMError as e:
        typer.secho(str(e), fg=typer.colors.RED, err=True)
        return diagnose.load_diagnoses(out, settings.model)


def _finish(settings, out: Path, diagnoses) -> None:
    import json

    from vra.report.render import render_report
    from vra.storage import db

    manifest = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
    events = json.loads((out / "events.json").read_text(encoding="utf-8"))
    curve = json.loads((out / "curve.json").read_text(encoding="utf-8"))["raw"]
    conn = db.connect(settings.db_path)
    db.save_analysis(
        conn,
        video={
            "id": manifest["id"],
            "platform": manifest["platform"],
            "external_id": manifest.get("external_id"),
            "title": manifest.get("title"),
            "duration_s": manifest["duration"],
            "published_at": manifest.get("published_at"),
            "profile": manifest.get("profile"),
            "file_path": manifest.get("file"),
            "created_at": manifest.get("created_at"),
        },
        curve=curve,
        metrics={
            "average_retention": events["average_retention"],
            "hook_loss_pp": events["hook"]["loss_pp"],
            **{f"retention_{k}": v for k, v in events["hook"]["checkpoints"].items()},
        },
        events=events["events"],
        diagnoses=diagnoses.model_dump(mode="json") if diagnoses else None,
    )
    conn.close()
    path = render_report(out, manifest, diagnoses)
    if diagnoses and diagnoses.entries and diagnoses.backend == "api":
        typer.echo(f"Koszt diagnoz łącznie: ${diagnoses.total.cost_usd:.4f}")
    typer.secho(f"\nRaport: {path.resolve()}", fg=typer.colors.GREEN)


def _mmss(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


@app.command()
def report(analysis_id: str) -> None:
    """(Re)generuj raport HTML dla zapisanej analizy."""
    from vra.analysis.diagnose import load_diagnoses

    settings = get_settings()
    out = settings.analysis_dir(analysis_id)
    if not (out / "events.json").exists():
        raise typer.BadParameter(f"Brak analizy z krzywą w {out}.")
    d = load_diagnoses(out, settings.model)
    _finish(settings, out, d if d.entries else None)


@app.command()
def patterns() -> None:
    """Analiza wzorców ze wszystkich zapisanych materiałów."""
    _not_yet("vra patterns", "Etap 4")


if __name__ == "__main__":
    app()
