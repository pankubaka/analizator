# Studio — zaplecze kanału YouTube

Lokalna aplikacja webowa do pracy nad kanałem: tablica etapów produkcji, backlog pomysłów i kalendarz publikacji.
Rozróżnia typy materiałów: **recenzja gry**, **akcesorium / sprzęt**, **felieton**.
Kolejne kroki (research, scenariusze, asystent AI, analizator retencji) opisuje [docs/PLAN.md](docs/PLAN.md).

## Uruchomienie na Macu

```bash
brew install uv          # jednorazowo
uv sync
uv run studio serve      # http://127.0.0.1:8765
```

Baza SQLite leży w `~/.vra/studio.db` (zmienisz przez `STUDIO_DATA_DIR` w `.env`). Kopia zapasowa = skopiowanie tego pliku.

## Dostęp z telefonu (Tailscale)

1. Zainstaluj Tailscale na Macu i na telefonie, zaloguj się tym samym kontem.
2. Na Macu uruchom `uv run studio serve --share` (nasłuch na wszystkich interfejsach).
3. Na telefonie otwórz `http://<nazwa-maca>:8765`, gdzie nazwa to nazwa Maca w aplikacji Tailscale
   (albo jego adres `100.x.y.z`). W Safari: „Udostępnij → Do ekranu początkowego”, żeby mieć ikonę jak aplikacja.

Aplikacja nie ma logowania, dlatego `--share` używaj tylko w zaufanej sieci (Tailscale albo domowe Wi-Fi).
Mac musi być włączony i nie uśpiony.

## Asystent researchu (Claude)

Zakładka „Research” w karcie filmu może szukać faktów w sieci przez Claude API.
Dostęp: `ant auth login` (logowanie w przeglądarce) albo `ANTHROPIC_API_KEY=` w pliku `.env`.
Model ustawisz przez `STUDIO_MODEL` (domyślnie `claude-sonnet-5-5`). Koszt każdego zapytania
widać przy wynikach; jedno zapytanie to zwykle kilka centów.

## Rozwój

```bash
uv run pytest
uv run ruff check . && uv run ruff format .
uv run studio serve --reload
```

## Analizator retencji (`vra`, SPEC.md)

Osobne CLI w tym samym repo. Ciężkie zależności (faster-whisper, OpenCV, ONNX) są opcjonalne, więc najpierw:

```bash
uv sync --extra analyzer
uv run vra --help
```

Wymaga ffmpeg i ffprobe w `PATH` (`brew install ffmpeg`).

### Analiza offline (Etap 1)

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
uv run python tests/vra/vra_sample.py data/sample-src --seconds 60
uv run vra analyze --file data/sample-src/sample.mp4 --curve-file data/sample-src/sample_curve.csv
```
