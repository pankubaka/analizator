# CLAUDE.md — Video Retention Analyzer (VRA)

Lokalne narzędzie CLI, które łączy krzywą retencji wideo (YouTube / Facebook / Instagram) z tym, co faktycznie dzieje się w filmie (klatki, mowa, tekst na ekranie, montaż, audio), wskazuje miejsca spadków retencji, stawia hipotezy „dlaczego” i proponuje konkretne poprawki. Wynik: raport HTML + zapis w lokalnej bazie do analizy wzorców między materiałami.

Pełna specyfikacja i etapy: **SPEC.md**. Przed rozpoczęciem pracy nad nowym etapem przeczytaj odpowiednią sekcję SPEC.md.

## Kontekst użytkownika

- Właściciel: twórca wideo (kanał YouTube o Nintendo, rolki) i social media manager marki sprzętowej. Analizuje zarówno długie filmy YT, jak i krótkie pionowe formaty.
- Raporty i sugestie generujemy **po polsku**. Kod, nazwy zmiennych, commity i komentarze — po angielsku.
- Użytkownik nie chce ręcznej roboty: wszystko, co da się pobrać z API albo wyciągnąć z pliku, ma być automatyczne. Jedyny dopuszczalny ręczny krok to screenshot wykresu retencji z Instagrama albo TikToka (ich API nie udostępniają krzywej).

## Stack

- Python 3.12+, zarządzanie projektem przez **uv** (`uv add`, `uv run`). Bez pip/poetry.
- CLI: **Typer**. Konfiguracja: **pydantic-settings** + `.env`.
- Wideo/audio: **ffmpeg / ffprobe** (systemowe, wywoływane przez `subprocess`), bez moviepy.
- Transkrypcja: **faster-whisper** (lokalnie, `VRA_WHISPER_MODEL`, domyślnie `auto`: `large-v3` na GPU, `small` na CPU), z timestampami na poziomie słów.
- OCR: **rapidocr-onnxruntime** (lekki, działa offline). Klatki z okien spadków i tak trafiają do modelu vision, więc OCR służy głównie do indeksu tekstu z całego filmu.
- Wykrywanie cięć: **PySceneDetect** (ContentDetector).
- Analiza krzywej: numpy + scipy (Savitzky–Golay, pochodna).
- LLM: domyślnie `claude -p` w ramach subskrypcji Claude (`VRA_LLM_BACKEND=claude-code`). Płatne **Anthropic API** (`api`) jest tylko opcją, nie zakładaj go. Model z configu (`VRA_MODEL`), domyślnie `claude-sonnet-5-5`, zawsze przekazywany jawnie; do odczytu wykresu z obrazka i analizy klatek używamy wejścia obrazkowego.
- YouTube: `google-api-python-client` + `google-auth-oauthlib` (YouTube Analytics API v2 + YouTube Data API v3).
- Meta: zwykłe `httpx` do Graph API.
- Baza: **SQLite** przez `sqlite3` albo SQLModel — bez serwera.
- Raport: **Jinja2** → pojedynczy, samowystarczalny plik HTML (inline CSS/JS, wykres krzywej przez wbudowany SVG albo Chart.js z CDN jsdelivr), miniatury klatek jako base64 lub ścieżki względne.
- Testy: **pytest**. Lint/format: **ruff**.

## Komendy

```bash
uv sync                                  # instalacja zależności
uv run vra auth youtube                  # jednorazowy OAuth (zapisuje token do ~/.vra/)
uv run vra analyze "data/input/Tytuł"    # folder materiału: wideo + screenshoty albo CSV
uv run vra analyze --youtube <VIDEO_ID> --file path/to/master.mp4
uv run vra analyze --file reel.mp4 --curve-image ig_retention.png --platform instagram
uv run vra analyze --facebook <VIDEO_ID> --file reel.mp4
uv run vra report <analysis_id>          # (re)generuj raport HTML
uv run vra open [ID]                     # lista raportów albo jeden raport
uv run vra patterns                      # analiza wzorców ze wszystkich zapisanych materiałów
uv run pytest
uv run ruff check . && uv run ruff format .
```

Zwykły `ffmpeg` z Homebrew nie ma filtra `drawtext`. Pełne testy na Macu uruchamiaj z `ffmpeg-full`:

```bash
PATH="$(brew --prefix ffmpeg-full)/bin:$PATH" uv run pytest
```

## Architektura

Kod jest w `src/vra/`:

- `cli.py` (Typer) i `pipeline.py` (kolejność etapów, pomijanie gotowych) spinają całość; ustawienia i progi w `config.py`.
- `sources/`: krzywe, metadane i statystyki z API, plików i screenshotów.
- `media/`: ffprobe, klatki, cięcia, transkrypcja, OCR, audio.
- `curve/`: wspólny model krzywej i wykrywanie zdarzeń.
- `analysis/`: paczki kontekstu, prompty (PL), wywołania Claude (`llm.py`), diagnozy.
- `storage/` (SQLite), `report/` (raport i lista), `patterns/` (wzorce między materiałami, osobno dla platform).
- `config/profiles/*.yaml`: profile kanałów. `data/<analysis_id>/`: artefakty jednej analizy (poza gitem).

Przepływ: `source → RetentionCurve` ‖ `media → MediaIndex` → `detect → events` → `context → LLM → diagnoses` → `db` → `report`.

Każdy etap zapisuje wynik do `data/<analysis_id>/` (`curve.json`, `transcript.json`, `scenes.json`, `ocr.json`, `audio.json`, `events.json`, `diagnoses.json`) i **pomija się, jeśli plik już istnieje** (flaga `--force` wymusza przeliczenie). Dzięki temu poprawki w promptach nie wymagają ponownej transkrypcji.

## Zasady

- **Sekrety** tylko w `.env` i `~/.vra/` (tokeny OAuth). `.env`, `data/`, `~/.vra` nigdy nie trafiają do gita. Utrzymuj `.env.example` z pustymi kluczami.
- **Koszt LLM pod kontrolą**: do modelu wysyłamy klatki tylko z okien wokół zdarzeń (domyślnie ±5 s, max ~10 klatek na okno, długi bok 768 px, JPEG q≈80) + jedną zbiorczą paczkę dla hooka. Nigdy całego filmu klatka po klatce. Przed wywołaniem wypisz szacunkowy koszt; `--dry-run` buduje paczki bez wysyłania.
- **Odpowiedzi LLM zawsze jako JSON** walidowany przez pydantic. Przy błędzie walidacji — jedna próba naprawy, potem zapis surowej odpowiedzi i ostrzeżenie.
- **Hipotezy, nie wyroki**: każda diagnoza ma `confidence` (low/medium/high) i `evidence` odwołujące się do konkretnych sygnałów (timestamp, cytat, opis klatki). Prompt zabrania zgadywania bez dowodu.
- Krzywe z różnych źródeł normalizuj do wspólnego modelu: `t` w sekundach, `retention` jako ułamek (YouTube `audienceWatchRatio` bywa > 1 — zachowaj to, bo oznacza powtórki).
- Funkcje media/ i curve/ mają być czyste i testowalne bez sieci. Wywołania API i LLM izolowane w sources/ i analysis/llm.py, mockowane w testach.
- Nie dodawaj zależności bez potrzeby; preferuj ffmpeg zamiast bibliotek Pythona do obróbki wideo.
- Pracuj etapami ze SPEC.md. W trakcie uruchamiaj testy zmienianych modułów, na koniec etapu raz pełny `pytest`. Potem krótka notka w `CHANGELOG.md`.
