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

## Studio zawsze dostępne (usługa w tle)

Zamiast uruchamiać `serve` w Terminalu, możesz zainstalować Studio jako usługę macOS. Startuje
samo po zalogowaniu, wstaje po awarii i od razu działa z `--share` (telefon przez Tailscale).

```bash
cd ~/ścieżka/do/analizator      # folder projektu (tam, gdzie jest .env)
uv sync
uv run studio service install   # instaluje i uruchamia w tle
uv run studio service status    # czy działa
uv run studio service restart   # po każdym git pull, żeby wczytać nową wersję
uv run studio service uninstall # wyłączenie
```

Logi: `~/Library/Logs/studio.log`. Żeby Mac mini nie zasypiał: Ustawienia systemowe → Energia →
włącz „Zapobiegaj automatycznemu usypianiu, gdy ekran jest wyłączony”. Usługa działa, gdy jesteś
zalogowany na Macu (także przy zablokowanym ekranie). Po restarcie Maca włącz automatyczne
logowanie albo zaloguj się raz, a Studio wystartuje samo.

## Asystenci (Claude)

Asystent researchu (zakładka „Research”) i asystent scenariusza (zakładka „Asystent”) korzystają
z Claude. Asystent układa konspekt, proponuje tezę, hooki, miniaturę i 3 tytuły do testu A/B oraz robi kontrolę jakości.
Propozycje asystenta scenariusza trzeba przyjąć na podglądzie, zanim trafią do scenariusza.

### Przez abonament Claude (domyślnie)

Studio uruchamia na Macu Claude Code (`claude -p`) zalogowany Twoim kontem Claude, więc
zapytania liczą się do limitów abonamentu zamiast kredytów API.

1. Zainstaluj Claude Code: `curl -fsSL https://claude.ai/install.sh | bash`
2. Wpisz `claude` w Terminalu, wybierz logowanie kontem Claude (abonament) i zamknij go po
   zalogowaniu (`/exit`).
3. Uruchom Studio jak zwykle: `uv run studio serve`. W zakładkach asystentów zobaczysz
   „abonament Claude przez Claude Code”.

Studio usuwa z otoczenia `ANTHROPIC_API_KEY`, zanim wywoła `claude`, żeby zawsze szło przez
abonament. Jeśli `claude` jest w nietypowym miejscu, ustaw `STUDIO_CLAUDE_BIN` w `.env`.

### Przez Claude API (płatne za tokeny)

Ustaw `STUDIO_LLM_BACKEND=api` i `ANTHROPIC_API_KEY=` w pliku `.env` (albo `ant auth login`).
Koszt każdego zapytania widać przy wynikach. Model: `STUDIO_MODEL` (domyślnie `claude-sonnet-5-5`).

## Rozwój

```bash
uv run pytest
uv run ruff check . && uv run ruff format .
uv run studio serve --reload
```
