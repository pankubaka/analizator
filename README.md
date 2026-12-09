# Video Retention Analyzer (VRA)

Lokalne narzędzie CLI, które łączy krzywą retencji wideo z tym, co dzieje się w filmie, wskazuje spadki retencji i (od Etapu 2) proponuje poprawki. Pełna specyfikacja: [SPEC.md](SPEC.md), zasady pracy: [CLAUDE.md](CLAUDE.md), postęp: [CHANGELOG.md](CHANGELOG.md).

## Wymagania

- [uv](https://docs.astral.sh/uv/) (Python 3.12 zainstaluje się sam)
- ffmpeg i ffprobe w `PATH` (`brew install ffmpeg`)

## Start

```bash
uv sync
cp .env.example .env
uv run vra --help
uv run pytest
```

## Analiza offline (Etap 1)

Krzywa z pliku JSON/CSV + lokalny plik wideo, bez żadnego API:

```bash
uv run vra analyze --file master.mp4 --curve-file retencja.csv --platform youtube
```

Wyniki trafiają do `data/<id>/`: `probe.json`, `curve.json`, `events.json`, `frames/` (klatki co 1 s + gęste klatki w oknach zdarzeń), `scenes.json`, `transcript.json`, `ocr.json`, `audio.json`. Ponowne uruchomienie korzysta z cache; `--force` przelicza wszystko, `--skip transcript` (itd.) pomija wybrane kroki.

Pierwsza transkrypcja pobiera model faster-whisper z Hugging Face (`small` na CPU, `large-v3` na GPU; zmienisz to w `VRA_WHISPER_MODEL`).

### Format pliku krzywej

CSV z nagłówkiem albo JSON. Czas w sekundach (`t`, `time`, `seconds`) albo pozycja względna (`elapsedVideoTimeRatio`, `ratio`; wtedy długość bierze się z wideo albo `--duration`). Retencja jako ułamek (`retention`, `audienceWatchRatio`) albo w procentach (wartości > 5 są dzielone przez 100). Opcjonalnie `relativeRetentionPerformance`.

```csv
elapsedVideoTimeRatio,audienceWatchRatio
0.00,1.02
0.01,0.95
```

```json
{"t": [0, 1, 2], "retention": [1.0, 0.93, 0.9], "duration": 60}
```

### Przykładowy materiał

```bash
uv run python tests/sample.py data/sample-src --seconds 60
uv run vra analyze --file data/sample-src/sample.mp4 --curve-file data/sample-src/sample_curve.csv
```
