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


VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"}
CURVE_SUFFIXES = {".csv", ".json"}


STATS_NAMES = {"stats.txt", "statystyki.txt", "stats.yaml", "stats.yml"}


def _scan_folder(folder: Path) -> dict:
    """A material's folder: one video, screenshots (chart and/or stats), a curve file, stats.txt."""
    if not folder.is_dir():
        raise typer.BadParameter(f"{folder} nie jest folderem.")
    groups: dict[str, list[Path]] = {"video": [], "images": [], "curve": [], "stats": []}
    for p in sorted(folder.iterdir()):
        if p.name.startswith("."):
            continue
        ext = p.suffix.lower()
        if p.name.lower() in STATS_NAMES:
            groups["stats"].append(p)
        elif ext in VIDEO_SUFFIXES:
            groups["video"].append(p)
        elif ext in IMAGE_SUFFIXES:
            groups["images"].append(p)
        elif ext in CURVE_SUFFIXES:
            groups["curve"].append(p)
    found: dict = {}
    for key in ("video", "curve", "stats"):
        files = groups[key]
        if len(files) > 1:
            names = ", ".join(f.name for f in files)
            raise typer.BadParameter(f"W {folder.name} jest kilka plików typu {key} ({names}); zostaw jeden.")
        if files:
            found[key] = files[0]
    if groups["images"]:
        found["images"] = groups["images"]
    return found


def _read_screens(
    settings, images: list[Path], out: Path, *, force: bool
) -> tuple[Path | None, dict, str | None]:
    """Classify screenshots (retention chart vs stats) and read their numbers; cached per image."""
    import json

    from vra.analysis import llm
    from vra.sources import stats as st
    from vra.sources.curve_from_image import HEIF_SUFFIXES, convert_heif

    cache_path = out / "screens.json"
    cache = {} if force or not cache_path.exists() else json.loads(cache_path.read_text(encoding="utf-8"))
    client = None
    chart: Path | None = None
    metrics: dict[str, float] = {}
    published: str | None = None
    for image in images:
        sha = st.image_sha(image)
        entry = cache.get(sha)
        if entry is not None and "published_day" not in entry["reading"]:
            entry = None  # read before publish dates were extracted
        if entry is None:
            if client is None:
                made = _llm_client(settings)
                if made is None:
                    typer.secho("Bez modelu nie odczytam screenshotów.", fg=typer.colors.YELLOW, err=True)
                    break
                client = made[0]
            src = image
            if image.suffix.lower() in HEIF_SUFFIXES:
                (out / "screens").mkdir(parents=True, exist_ok=True)
                src = out / "screens" / f"{sha}.png"
                if not src.exists():
                    convert_heif(image, src)
            typer.echo(f"Odczyt screenshota {image.name}…")
            try:
                reading, _ = st.read_screen(client, src, model=settings.model)
            except llm.LLMError as e:
                typer.secho(str(e), fg=typer.colors.YELLOW, err=True)
                continue
            entry = {"file": image.name, "reading": reading.model_dump(mode="json")}
            cache[sha] = entry
        reading = st.ScreenReading.model_validate(entry["reading"])
        kinds = {"retention_chart": "wykres retencji", "stats": "statystyki", "both": "wykres + statystyki"}
        typer.echo(f"  ✓ {image.name}: {kinds.get(reading.kind, 'inne')}, {len(reading.stats)} liczb")
        if chart is None and reading.kind in ("retention_chart", "both"):
            chart = image
        for k, v in st.screen_stats(reading).items():
            metrics.setdefault(k, v)
        published = published or st.published_date(reading)
    if cache:
        out.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    if chart is None and len(images) == 1:
        chart = images[0]
    return chart, metrics, published


@app.command()
def analyze(
    folder: Annotated[
        Path | None,
        typer.Argument(
            help="Folder materiału (np. data/input/Tytuł): wideo + screenshot albo CSV; nazwa = tytuł.",
            show_default=False,
        ),
    ] = None,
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
    facebook: Annotated[
        str | None, typer.Option("--facebook", help="ID wideo/rolki na Facebooku (krzywa z Graph API).")
    ] = None,
    curve_image: Annotated[
        Path | None,
        typer.Option("--curve-image", help="Screenshot wykresu retencji (Instagram, TikTok; PNG/JPG/HEIC)."),
    ] = None,
    stats_image: Annotated[
        list[Path] | None,
        typer.Option(
            "--stats-image", help="Screenshot statystyk (wyświetlenia, pominięcia…); można powtarzać."
        ),
    ] = None,
    stats_file: Annotated[
        Path | None, typer.Option("--stats-file", help="Plik stats.txt: `wyświetlenia: 12,3 tys.` w liniach.")
    ] = None,
    style: Annotated[
        str | None,
        typer.Option(
            "--style", help="Styl materiału, np. inspiracyjna, scenka, gameplay (zamiast oceny AI)."
        ),
    ] = None,
    instagram: Annotated[
        str | None, typer.Option("--instagram", help="ID rolki na Instagramie (metryki z Graph API).")
    ] = None,
    avg_watch_time: Annotated[
        str | None,
        typer.Option("--avg-watch-time", help="Średni czas oglądania z aplikacji (np. 12.4 albo 0:12)."),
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
    open_report: Annotated[
        bool | None,
        typer.Option("--open/--no-open", help="Otwórz raport w przeglądarce (domyślnie VRA_OPEN_REPORTS)."),
    ] = None,
) -> None:
    """Analizuj materiał: krzywa + indeks mediów + zdarzenia + diagnoza AI + raport HTML."""
    from vra.pipeline import slugify

    images = list(stats_image or [])
    if folder is not None:
        found = _scan_folder(folder)
        file = file or found.get("video")
        curve_file = curve_file or found.get("curve")
        stats_file = stats_file or found.get("stats")
        images += [p for p in found.get("images", []) if p not in images and p != curve_image]
        title = title or folder.name
        analysis_id = analysis_id or slugify(folder.name)
        parts = [f"{k}: {v.name}" for k, v in found.items() if k != "images"]
        parts += [f"screenshot: {p.name}" for p in found.get("images", [])]
        typer.echo(f"Folder „{folder.name}” → " + (", ".join(parts) or "nic nie znaleziono"))
    if file is None and not any((curve_file, youtube, facebook, curve_image, images)):
        raise typer.BadParameter("Podaj --file, --curve-file, --curve-image, --youtube i/lub --facebook.")

    from vra.pipeline import STEPS, run_offline

    settings = get_settings()
    skip_set = set(skip or [])
    unknown = skip_set - set(STEPS)
    if unknown:
        raise typer.BadParameter(f"Nieznane kroki w --skip: {', '.join(sorted(unknown))}")
    profile_dict = _load_profile(settings, profile)

    curve = None
    published_at = None
    metrics: dict[str, float] = {}
    if youtube:
        from vra.sources import youtube as yt

        platform = Platform.youtube
        try:
            creds = yt.load_credentials(settings.vra_home)
            meta = yt.fetch_metadata(creds, youtube)
            title = title or meta.title
            published_at = meta.published_at
            metrics.update(meta.stats)
            if meta.thumbnail_url:
                from vra.media.thumb import THUMB, download_thumbnail

                thumb_dir = settings.analysis_dir(analysis_id or youtube)
                thumb_dir.mkdir(parents=True, exist_ok=True)
                download_thumbnail(meta.thumbnail_url, thumb_dir / THUMB)
            try:
                metrics.update(yt.fetch_stats(creds, meta))
            except Exception as e:  # stats are a bonus; never block the analysis
                typer.secho(f"YouTube: bez statystyk z Analytics ({e}).", fg=typer.colors.YELLOW, err=True)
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

    external_id = youtube
    if facebook:
        from vra.sources import facebook as fb
        from vra.sources.meta import MetaAPIError

        platform, external_id = Platform.facebook, facebook
        try:
            fmeta = fb.fetch_meta(settings.meta_access_token, facebook, settings.meta_graph_version)
            title = title or fmeta.title
            published_at = fmeta.created_time
            if curve_file is None and curve_image is None:
                curve = fb.fetch_curve(settings.meta_access_token, fmeta, settings.meta_graph_version)
                typer.echo(f"Facebook: krzywa {len(curve.t)} punktów")
        except (MetaAPIError, ValueError) as e:
            if curve_file is None and curve_image is None:
                typer.secho(str(e), fg=typer.colors.RED, err=True)
                raise typer.Exit(code=1) from e
            typer.secho(f"Facebook: {e}", fg=typer.colors.YELLOW, err=True)
    if instagram:
        from vra.sources import instagram as ig
        from vra.sources.meta import MetaAPIError

        platform, external_id = Platform.instagram, external_id or instagram
        try:
            metrics.update(
                ig.fetch_reel_metrics(settings.meta_access_token, instagram, settings.meta_graph_version)
            )
            typer.echo("Instagram: " + ", ".join(f"{k}={v:g}" for k, v in metrics.items()))
        except MetaAPIError as e:
            typer.secho(f"Instagram: {e} Pomijam metryki.", fg=typer.colors.YELLOW, err=True)
    from vra.sources import stats as st

    if (curve_image or images) and analysis_id is None:
        analysis_id = slugify((file or curve_image or images[0]).stem)
    metrics = st.normalize(metrics)
    if images:
        chart, screen_metrics, screen_published = _read_screens(
            settings, images, settings.analysis_dir(analysis_id), force=force
        )
        if curve_image is None and curve_file is None and curve is None:
            curve_image = chart
        for k, v in screen_metrics.items():
            metrics.setdefault(k, v)
        published_at = published_at or screen_published
    if stats_file is not None:
        metrics.update(st.parse_stats_file(stats_file))
        published_at = st.read_published(stats_file) or published_at
        style = style or st.read_style(stats_file)
    metrics = st.with_rates(metrics)
    if metrics:
        typer.echo(
            "Statystyki: "
            + ", ".join(
                f"{st.label(k)} {st.format_value(k, v)}"
                for k, v in metrics.items()
                if not k.endswith(st.VS_SUFFIX)
            )
        )
    if curve_image:
        from vra.sources.curve_from_image import parse_watch_time

        if platform == Platform.other:
            platform = Platform.instagram
        reported = parse_watch_time(avg_watch_time) or metrics.get("avg_watch_time_s")
        if reported:
            metrics["avg_watch_time_s"] = reported
        curve, file = _curve_from_image(
            settings,
            curve_image,
            video=file,
            analysis_id=analysis_id,
            duration=duration,
            reported_avg_s=reported,
            force=force,
        )

    if style:
        from vra.analysis.prompts import STYLES, parse_style

        key = parse_style(style)
        if key is None:
            raise typer.BadParameter(f"Nieznany styl „{style}”. Możliwe: {', '.join(STYLES.values())}.")
        sid = analysis_id or external_id or slugify((file or curve_file).stem)
        settings.analysis_dir(sid).mkdir(parents=True, exist_ok=True)
        (settings.analysis_dir(sid) / "style.txt").write_text(key + "\n", encoding="utf-8")
        typer.echo(f"Styl: {STYLES[key]}")

    result = run_offline(
        settings,
        video=file,
        curve_file=curve_file,
        curve=curve,
        platform=platform,
        fmt=fmt,
        analysis_id=analysis_id or external_id,
        duration=duration,
        force=force,
        skip=skip_set,
        title=title,
        external_id=external_id,
        published_at=published_at,
        metrics=metrics,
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
    _finish(
        settings,
        result.dir,
        diagnoses,
        open_report=False if dry_run else open_report,
        refresh_rules=bool(diagnoses and diagnoses.entries) and not dry_run and not no_llm,
    )


def _llm_client(settings):
    """(client, parallel workers) for the configured backend, or None with a printed reason."""
    from vra.analysis import llm

    if settings.llm_backend == "claude-code":
        if shutil.which(settings.claude_bin) is None:
            typer.secho(
                f"Nie znaleziono `{settings.claude_bin}` (Claude Code).", fg=typer.colors.YELLOW, err=True
            )
            return None
        return llm.ClaudeCodeClient(settings.claude_bin), 3
    if not _has_anthropic_credentials(settings.anthropic_api_key):
        typer.secho("Brak ANTHROPIC_API_KEY w .env.", fg=typer.colors.YELLOW, err=True)
        return None
    return llm.make_client(settings.anthropic_api_key), 4


def _curve_from_image(
    settings,
    image: Path,
    *,
    video: Path | None,
    analysis_id: str,
    duration: float | None,
    reported_avg_s: float | None,
    force: bool,
):
    """Read (or reuse) the curve from a screenshot; stores curve_image.json + the image copy."""
    from vra.analysis import llm
    from vra.sources import curve_from_image as cfi

    if not image.exists():
        raise typer.BadParameter(f"Nie ma pliku {image}.")
    out = settings.analysis_dir(analysis_id)
    record_path = out / "curve_image.json"
    record = None
    if record_path.exists() and not force:
        record = cfi.ImageCurveRecord.model_validate_json(record_path.read_text(encoding="utf-8"))
        typer.echo("  ↺ curve_image.json (cache)")
    if record is None:
        made = _llm_client(settings)
        if made is None:
            typer.secho("Odczyt krzywej ze screenshota wymaga modelu.", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1)
        try:
            name = cfi.store_image(image, out)
        except ValueError as e:
            raise typer.BadParameter(str(e)) from e
        typer.echo(f"Odczyt krzywej ze screenshota ({settings.model})…")
        try:
            reading, usage = cfi.read_curve_image(made[0], out / name, model=settings.model)
        except llm.LLMError as e:
            typer.secho(str(e), fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from e
        record = cfi.ImageCurveRecord(
            image=name,
            model=settings.model,
            reading=reading,
            check=cfi.CurveCheck(ok=True, warnings=[], start_pct=0),
            usage=usage,
        )

    tail_note = None
    if video is not None:
        from vra.media.probe import probe

        duration = probe(video).duration
        chart_s = record.reading.duration_s
        if cfi.has_extra_tail(duration, chart_s):
            samples = cfi.luma_samples(video, chart_s - 1.5, chart_s + 1.5)
            end = cfi.find_outro_start(samples, chart_s) or chart_s
            trimmed = out / "video_trimmed.mp4"
            if force or not trimmed.exists():
                cfi.trim_video(video, end, trimmed)
            tail_note = (
                f"Plik ma {duration:.1f} s, a wykres kończy się na {chart_s:g} s (pewnie plansza końcowa "
                f"po pobraniu z aplikacji). Analizuję pierwsze {end:.1f} s."
            )
            duration, video = end, trimmed
    duration = duration or record.reading.duration_s
    if not duration:
        raise typer.BadParameter("Nie znam długości rolki: podaj --file albo --duration.")
    curve = cfi.reading_to_curve(record.reading, duration, f"image:{image.name}")
    reported = reported_avg_s or record.reading.avg_watch_time_s
    record.check = cfi.check_curve(curve, reported)
    if tail_note:
        record.check.warnings.insert(0, tail_note)
    out.mkdir(parents=True, exist_ok=True)
    record_path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"  ✓ krzywa ze screenshota: {len(curve.t)} punktów, start {record.check.start_pct:.0f}%")
    for w in record.check.warnings:
        typer.secho(f"  ⚠ {w}", fg=typer.colors.YELLOW)
    return curve, video


HOOKS_MAX_CHARS = 40_000


def _load_hooks(settings) -> str | None:
    path = settings.hooks_file.expanduser()
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8").strip()
    if len(text) > HOOKS_MAX_CHARS:
        typer.secho(
            f"Baza hooków ma {len(text)} znaków; biorę pierwsze {HOOKS_MAX_CHARS}.", fg=typer.colors.YELLOW
        )
        text = text[:HOOKS_MAX_CHARS]
    return text or None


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
        metrics=m.metrics,
        hooks=_load_hooks(settings),
    )
    profile = PROFILES[m.format]
    existing = diagnose.load_diagnoses(out, settings.model)
    if no_llm:
        return existing if existing.entries else None

    cached_ids = (
        set() if force else {k for k, v in existing.entries.items() if diagnose.is_fresh(v, v.kind, meta)}
    )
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
    made = _llm_client(settings)
    if made is None:
        typer.secho("Pomijam diagnozę AI (raport powstanie bez niej).", fg=typer.colors.YELLOW, err=True)
        return existing if existing.entries else None
    client, workers = made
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


def _open_in_browser(path: Path) -> None:
    import webbrowser

    webbrowser.open(path.resolve().as_uri())


def _finish(
    settings, out: Path, diagnoses, *, open_report: bool | None = None, refresh_rules: bool = False
) -> None:
    import json

    from vra.report.index import build_index
    from vra.report.render import render_report
    from vra.storage import db

    manifest = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
    from vra.media.thumb import THUMB, frame_thumbnail

    video = Path(manifest["file"]) if manifest.get("file") else None
    if not (out / THUMB).exists() and video is not None and video.exists():
        frame_thumbnail(video, out / THUMB, manifest.get("duration") or 1.0)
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
            **manifest.get("metrics", {}),
        },
        events=events["events"],
        diagnoses=diagnoses.model_dump(mode="json") if diagnoses else None,
    )
    conn.close()
    path = render_report(out, manifest, diagnoses)
    if diagnoses and diagnoses.entries and diagnoses.backend == "api":
        typer.echo(f"Koszt diagnoz łącznie: ${diagnoses.total.cost_usd:.4f}")
    _refresh_patterns(settings, use_llm=refresh_rules, quiet=False)
    index = build_index(settings.data_dir)
    typer.secho(f"\nRaport: {path.resolve()}", fg=typer.colors.GREEN)
    typer.echo(f"Wszystkie raporty: {index.resolve()}")
    if settings.open_reports if open_report is None else open_report:
        _open_in_browser(path)


def _mmss(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:04.1f}"


@app.command()
def report(
    analysis_id: str,
    open_report: Annotated[
        bool | None, typer.Option("--open/--no-open", help="Otwórz raport w przeglądarce.")
    ] = None,
) -> None:
    """(Re)generuj raport HTML dla zapisanej analizy."""
    from vra.analysis.diagnose import load_diagnoses

    settings = get_settings()
    out = settings.analysis_dir(analysis_id)
    if not (out / "events.json").exists():
        raise typer.BadParameter(f"Brak analizy z krzywą w {out}.")
    d = load_diagnoses(out, settings.model)
    _finish(settings, out, d if d.entries else None, open_report=open_report)


@app.command("open")
def open_cmd(
    analysis_id: Annotated[str | None, typer.Argument(help="Bez ID: lista wszystkich raportów.")] = None,
) -> None:
    """Otwórz w przeglądarce listę raportów albo raport jednej analizy."""
    from vra.report.index import build_index

    settings = get_settings()
    index = build_index(settings.data_dir)
    if analysis_id is None:
        _open_in_browser(index)
        return
    path = settings.analysis_dir(analysis_id) / "report.html"
    if not path.exists():
        raise typer.BadParameter(f"Nie ma raportu {path}. Wygeneruj go: vra report {analysis_id}")
    _open_in_browser(path)


def _refresh_patterns(settings, *, use_llm: bool, force: bool = False, quiet: bool = False) -> Path | None:
    """Rebuild data/patterns-<platform>.html, one per platform; rules only when the stats changed."""
    from vra.patterns import aggregate
    from vra.storage import db

    if not settings.db_path.exists():
        return None
    conn = db.connect(settings.db_path)
    try:
        everything = aggregate.collect(conn, settings.data_dir)
        platforms = sorted({v.platform for v in everything.videos}, key=lambda p: (p != "youtube", p))
        per = {p: aggregate.collect(conn, settings.data_dir, platform=p) for p in platforms}
    finally:
        conn.close()
    old = settings.data_dir / "patterns.html"  # pre-split page mixed all platforms
    for stale in (old, settings.data_dir / "patterns.json"):
        stale.unlink(missing_ok=True)
    first = None
    for p in platforms:
        path = _platform_patterns(settings, per[p], p, platforms, use_llm=use_llm, force=force, quiet=quiet)
        first = first or path
    return first


def _platform_patterns(settings, stats, platform, platforms, *, use_llm, force, quiet) -> Path:
    from vra.analysis import llm
    from vra.patterns import rules
    from vra.patterns.report import PLATFORM_LABELS, render_patterns

    cache = settings.data_dir / f"patterns-{platform}.json"
    record = rules.load(cache)
    note = None
    if len(stats.videos) < 2:
        record, note = None, "Reguły pojawią się, gdy będą co najmniej 2 przeanalizowane materiały."
    elif use_llm:
        made = _llm_client(settings)
        if made is None:
            note = "Bez modelu: same statystyki."
        else:
            if not quiet:
                from vra.report.render import plural

                n = plural(len(stats.videos), "materiał", "materiały", "materiałów")
                label = PLATFORM_LABELS.get(platform, platform)
                typer.echo(f"Wzorce {label}: {n}, reguły przez {settings.model}…")
            try:
                record, cached = rules.generate(
                    made[0], stats, model=settings.model, cache=cache, effort=settings.effort, force=force
                )
                if cached and not quiet:
                    typer.echo("  ↺ patterns.json (cache: dane się nie zmieniły)")
            except llm.LLMError as e:
                typer.secho(f"Wzorce: {e}", fg=typer.colors.YELLOW, err=True)
    elif record is not None and record.key != rules.stats_key(rules.build_prompt(stats), record.model):
        note = "Reguły są sprzed ostatnich analiz; odświeżą się przy kolejnym `vra patterns`."
    return render_patterns(
        settings.data_dir, stats, record, rules_note=note, platform=platform, platforms=platforms
    )


@app.command()
def patterns(
    no_llm: Annotated[bool, typer.Option("--no-llm", help="Same statystyki, bez reguł od AI.")] = False,
    force: Annotated[bool, typer.Option("--force", help="Wygeneruj reguły od nowa.")] = False,
    show: Annotated[bool, typer.Option("--show", help="Wypisz statystyki w terminalu.")] = False,
    open_report: Annotated[
        bool | None, typer.Option("--open/--no-open", help="Otwórz raport wzorców w przeglądarce.")
    ] = None,
) -> None:
    """Wzorce ze wszystkich zapisanych materiałów → data/patterns.html."""
    from vra.patterns import aggregate
    from vra.report.index import build_index
    from vra.storage import db

    settings = get_settings()
    if show and settings.db_path.exists():
        conn = db.connect(settings.db_path)
        typer.echo(aggregate.stats_text(aggregate.collect(conn, settings.data_dir)))
        conn.close()
    path = _refresh_patterns(settings, use_llm=not no_llm, force=force)
    if path is None:
        typer.secho("Brak zapisanych analiz. Najpierw `vra analyze`.", fg=typer.colors.YELLOW)
        raise typer.Exit(code=1)
    build_index(settings.data_dir)
    typer.secho(f"Wzorce: {path.resolve()}", fg=typer.colors.GREEN)
    if settings.open_reports if open_report is None else open_report:
        _open_in_browser(path)


if __name__ == "__main__":
    app()
