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

## Diagnoza AI i raport (Etap 2)

Diagnozy domyślnie idą przez `claude -p`, czyli Claude Code zalogowany Twoją subskrypcją Claude (bez opłat za API, liczy się do limitów subskrypcji). Wystarczy raz `claude auth login`. Alternatywnie `VRA_LLM_BACKEND=api` i klucz `ANTHROPIC_API_KEY` w `.env`. Bez żadnego z nich raport HTML powstaje z samymi danymi.

```bash
# krzywa z eksportu YouTube Studio
uv run vra analyze --file master.mp4 --curve-file Wszystkie.csv --platform youtube --title "Tytuł filmu"
# albo krzywa i metadane prosto z YouTube (po jednorazowym `uv run vra auth youtube`)
uv run vra analyze --youtube <VIDEO_ID> --file master.mp4
# najpierw sam szacunek kosztu
uv run vra analyze --youtube <VIDEO_ID> --file master.mp4 --dry-run
# raport od nowa z zapisanych danych
uv run vra report <analysis_id>
```

Raport: `data/<id>/report.html` otwiera się sam w przeglądarce po analizie (`--no-open` albo `VRA_OPEN_REPORTS=0` to wyłącza; działa offline, miniatury z katalogu `frames/` obok). Lista wszystkich analiz jest w `data/index.html` i odświeża się po każdej analizie, więc wystarczy ją raz dodać do zakładek. Z terminala: `uv run vra open` (lista) albo `uv run vra open <id>` (raport). Profil kanału: `--profile kanal-nintendo` (plik `config/profiles/kanal-nintendo.yaml`, wzór w `example.yaml`).

## Wzorce między materiałami i TikTok (Etap 4)

Najprościej: jeden folder na materiał w `data/input/`, w nim plik wideo i screenshot wykresu (albo `Wszystkie.csv`). Nazwa folderu staje się tytułem.

```bash
uv run vra analyze "data/input/GTA VI Zapomniales" --platform instagram
```

W folderze mogą być też screenshoty statystyk (Instagram: „Statystyki rolek”, TikTok: analityka filmu, YouTube Studio: przegląd filmu). Analizator sam rozpozna, który screenshot to wykres retencji, a który statystyki. Zamiast screenshotów można dać `stats.txt`:

```
wyświetlenia: 48,2 tys.
udostępnienia: 1 012
współczynnik pominięć: 45,6%
hit: tak
```

Dla YouTube'a statystyki pobierają się z API (po `vra auth youtube`). Hit to materiał oznaczony `hit: tak` albo z co najmniej 1,5× medianą wyświetleń na swojej platformie; raport wzorców porównuje hity z resztą.

Plik pobrany z aplikacji zwykle ma doklejoną planszę końcową (logo, przyciemniony kadr); jeśli jest dłuższy niż wykres, analizator sam ją odcina.

```bash
uv run vra patterns            # statystyki + reguły od AI → data/patterns.html (otwiera się sam)
uv run vra patterns --show     # dodatkowo statystyki w terminalu
uv run vra patterns --no-llm   # same statystyki
# TikTok: krzywa ze screenshota z aplikacji (API TikToka nie podaje krzywej retencji)
uv run vra analyze --file tiktok.mp4 --curve-image tiktok_retencja.png --platform tiktok
```

Raport wzorców porównuje zjawiska w spadkach i w momentach, gdzie widzowie zostają, typy hooków, tempo montażu i platformy, a na górze daje do 5 reguł na kolejne materiały. Odświeża się sam po każdej analizie z diagnozą; reguły liczą się od nowa tylko wtedy, gdy doszły nowe dane. Wiarygodne wzorce pojawiają się od ok. 5 materiałów, wcześniej to wczesne sygnały.

## Instagram i Facebook (Etap 3)

```bash
# Instagram: krzywa ze screenshota (Statystyki rolki → Utrzymanie uwagi), średni czas oglądania do kontroli
uv run vra analyze --file reel.mp4 --curve-image ig_retencja.png --avg-watch-time 0:09 --platform instagram
# z tokenem Meta: metryki rolki (wyświetlenia, zasięg, zapisania, średni czas) prosto z API
uv run vra analyze --file reel.mp4 --curve-image ig_retencja.png --instagram <MEDIA_ID>
# Facebook: krzywa i metadane rolki z Graph API
uv run vra analyze --facebook <VIDEO_ID> --file reel.mp4
```

Odczyt wykresu robi Claude (ta sama subskrypcja co diagnozy) i zapisuje go w `data/<id>/curve_image.json`; ponowne uruchomienie nie czyta obrazka drugi raz (`--force` wymusza). Odczyt jest sprawdzany: start ok. 100%, brak wzrostów ponad 3 pp, średni czas z pola pod krzywą zgodny z podanym (±25%). Ostrzeżenia pojawiają się w konsoli i w raporcie, a w rozwijanej sekcji raportu odczytana krzywa jest nałożona na screenshot.

Token Meta (`META_ACCESS_TOKEN` w `.env`) to token strony / konta firmowego z uprawnieniami `read_insights`, `pages_read_engagement` i `instagram_manage_insights`. Wersja Graph API: `META_GRAPH_VERSION` (domyślnie `v25.0`).

### Eksport krzywej z YouTube Studio

Analityka → film → Tryb zaawansowany → raport „Utrzymanie uwagi odbiorców” → ikona pobierania. Z ZIP-a potrzebny jest `Wszystkie.csv` (kolumny „Pozycja filmu (%)” i „Bezwzględny wskaźnik utrzymania uwagi odbiorców (%)”).

### OAuth YouTube

W Google Cloud Console włącz YouTube Analytics API i YouTube Data API v3, utwórz klienta OAuth typu „Aplikacja komputerowa” i zapisz pobrany JSON jako `~/.vra/client_secret.json`. Potem `uv run vra auth youtube`.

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
