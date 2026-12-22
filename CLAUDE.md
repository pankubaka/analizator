# CLAUDE.md — Studio

Lokalna aplikacja webowa do prowadzenia kanału YouTube: tracker filmów, backlog, kalendarz, research i scenariusze z asystentami Claude. Działa jako serwer na Macu, z telefonu przez Tailscale.

Plan i kolejność prac: **docs/PLAN.md**. Obsługa z punktu widzenia użytkownika: **README.md**.

## Kontekst użytkownika

- Właściciel: twórca wideo (kanał YouTube o Nintendo, rolki) i social media manager marki sprzętowej.
- Interfejs, propozycje asystentów, README i CHANGELOG są **po polsku**. Kod, nazwy zmiennych, commity i komentarze — po angielsku.
- Użytkownik nie chce ręcznej roboty: wszystko, co da się pobrać z API albo wyciągnąć z pliku, ma być automatyczne.

## Stack

- Python 3.12+, zarządzanie projektem przez **uv** (`uv add`, `uv run`). Bez pip/poetry.
- **FastAPI** + **Jinja2** (szablony renderowane na serwerze, drobny JS w szablonach), **Typer** (CLI), **pydantic-settings** + `.env`.
- **SQLModel** na SQLite, plik `~/.vra/studio.db` (`STUDIO_DATA_DIR`).
- Claude: `STUDIO_LLM_BACKEND=auto`, czyli `claude -p` w ramach subskrypcji, jeśli `claude` jest zainstalowany. Płatne API jest tylko opcją. Model: `STUDIO_MODEL`.
- Testy: **pytest**. Lint/format: **ruff**.

## Komendy

```bash
uv sync
uv run studio serve [--share] [--reload]   # http://127.0.0.1:8765; --share: dostęp z telefonu
uv run pytest
uv run ruff check . && uv run ruff format .
```

## Architektura (`src/studio/`)

- `models.py`: model domeny (typ materiału decyduje, które pola i szablon obowiązują). `db.py`: silnik i sesja.
- `tracker.py`: tablica, backlog, kalendarz. `research/`, `scripts/`: operacje w `service.py`, asystenci w `assistant.py`.
- `scripts/templates.py`: szablony scenariuszy. Recenzja gry trzyma się skilla `game-review-planner` (sekcje 00–09).
- `llm.py`: jedyne miejsce wywołań Claude (`ask_json`), żeby testy mogły podstawić atrapę.
- `web/`: trasy, szablony HTML, style.

## Zasady

- **Asystent tylko proponuje.** Nic nie trafia do scenariusza, dopóki użytkownik nie przyjmie tego na podglądzie. Zachowuj jego opinie, nie wymyślaj faktów, braki oznaczaj `[do uzupełnienia]` / `[do sprawdzenia]` / `[do nagrania]`.
- **Odpowiedzi LLM zawsze jako JSON** walidowany przez pydantic, z jedną próbą naprawy.
- **Baza zawiera prawdziwą pracę użytkownika.** Testy używają bazy tymczasowej, nigdy `~/.vra/studio.db`. `create_all` tworzy brakujące tabele, ale nie zmienia istniejących: nowa kolumna wymaga migracji i próby na kopii bazy.
- **Sekrety** tylko w `.env` i `~/.vra/`, nigdy w gicie. Utrzymuj `.env.example` z pustymi kluczami.
- Aplikacja nie ma logowania. Domyślnie nasłuchuje tylko lokalnie; nie zmieniaj tego.
- Nie dodawaj zależności bez potrzeby.
- W trakcie uruchamiaj testy zmienianych modułów, na koniec raz pełny `pytest`. Zmiany widoczne dla użytkownika opisz w `CHANGELOG.md`.

## Analizator retencji (`vra`)

Późniejszy dodatek do Studio, który ma korzystać z tej samej bazy filmów. Specyfikacja: **SPEC.md**. Kodu nie ma jeszcze na `main`: jest na gałęziach `feat/stage-*`, razem z własnym `CLAUDE.md`. Pracując nad analizatorem, przełącz się na właściwą gałąź i stosuj tamte zasady. Przy scalaniu zachowaj oba zestawy instrukcji.
