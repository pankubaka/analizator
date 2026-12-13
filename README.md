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

## Asystenci (Claude)

Zakładka „Research” w karcie filmu może szukać faktów w sieci przez Claude API.
Dostęp: `ant auth login` (logowanie w przeglądarce) albo `ANTHROPIC_API_KEY=` w pliku `.env`.
Model ustawisz przez `STUDIO_MODEL` (domyślnie `claude-sonnet-5-5`). Koszt każdego zapytania
widać przy wynikach; jedno zapytanie to zwykle kilka centów.

Zakładka „Asystent” układa konspekt z notatek, proponuje tezę i hooki oraz robi kontrolę
jakości. Propozycje trzeba przyjąć na podglądzie, zanim trafią do scenariusza.

## Rozwój

```bash
uv run pytest
uv run ruff check . && uv run ruff format .
uv run studio serve --reload
```
