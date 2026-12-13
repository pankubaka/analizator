# Changelog

## 0.8.0 — 2026-12-13
- `studio service install|status|restart|uninstall`: Studio jako usługa w tle na macOS (launchd LaunchAgent). Start po zalogowaniu, restart po awarii, tryb `--share` dla telefonu, logi w `~/Library/Logs/studio.log`, PATH z `~/.local/bin`, żeby asystenci znajdowali Claude Code.
- `python -m studio` działa jak polecenie `studio`.

## 0.7.0 — 2026-12-13
- Asystent: „3 tytuły do testu A/B” — trzy tytuły o różnych kątach (pytanie z hooka, obietnica, opinia, porównanie), do ok. 60 znaków, dopasowane do zapisanej miniatury; licznik znaków z ostrzeżeniem o ucinaniu na telefonie. Dostępne, gdy scenariusz ma treść.
- Zaznaczone tytuły zapisują się w notatkach na karcie filmu jako lista do Test & Compare w YouTube Studio.

## 0.6.0 — 2026-12-13
- Asystent: „Zaproponuj miniaturę” — 3 różne układy miniatury na podstawie tezy, hooka i argumentów (główny obraz, tekst do 4 słów, emocja twarzy, kolory w stylu Pan Kubaka, potrzebne ujęcie), z podglądem 16:9 i wskazówkami. Dostępne, gdy scenariusz ma treść.
- Wybrany pomysł zapisuje się w notatkach na karcie filmu, a potrzebne ujęcie trafia do listy w sekcji 08.

## 0.5.1 — 2026-12-13
- Film na etapie „Pomysł” albo „Research” sam przechodzi do kolumny „Scenariusz”, gdy w scenariuszu pojawi się pierwsza treść (sekcje 00–07 albo karta argumentu), także po przyjęciu propozycji asystenta. Filmów z późniejszych etapów nie cofamy.

## 0.5.0 — 2026-12-13
- Asystenci mogą działać przez abonament Claude: Studio wywołuje Claude Code (`claude -p`) zalogowany kontem autora, z własnym promptem systemowym, schematem JSON odpowiedzi, bez narzędzi (research: tylko WebSearch/WebFetch) i w pustym katalogu roboczym.
- `STUDIO_LLM_BACKEND`: `auto` (domyślnie; Claude Code, jeśli jest zainstalowany), `claude_code` albo `api`. Zapytania z abonamentu oznaczone „w abonamencie” zamiast kosztu.
- Poprawka: `ANTHROPIC_API_KEY` z pliku `.env` jest teraz faktycznie używany przez tryb API.

## 0.4.0 — 2026-12-13
- Asystent scenariusza (zakładka „Asystent”) według zasad `game-review-planner`, z regułami dla akcesoriów i felietonów:
  - konspekt z notatek: nowa treść sekcji i nowe karty argumentów, pytania do autora;
  - 2–3 warianty tezy i 3–4 hooki w różnych kierunkach narracyjnych (z obietnicą, ujęciem i domknięciem w werdykcie);
  - kontrola jakości z sekcji 9 skilla (dla akcesoriów też ujawnienie źródła sprzętu).
- Nic nie trafia do scenariusza bez akceptacji: podgląd „teraz / propozycja”, wybór sekcji i kart, wybór tezy i hooka.
- Asystent widzi kartę filmu, obecny scenariusz i research; nie wymyśla faktów, braki oznacza znacznikami.
- Wspólny moduł `studio.llm` dla wywołań Claude (JSON + pydantic, jedna próba naprawy, koszt). Historia propozycji z kosztem.

## 0.3.0 — 2026-12-13
- Research przy filmie (zakładka „Research”): fakty, notatki, linki, pomiary i cytaty ze źródłem, statusem (do sprawdzenia / zweryfikowane / własne) i datą sprawdzenia.
- Przypinanie wpisów do kart argumentów; przypięte wpisy widać w edytorze scenariusza i na ściądze (niezweryfikowane z dopiskiem [do sprawdzenia]).
- Asystent researchu: Claude z wyszukiwaniem w sieci zapisuje fakty ze źródłami jako „do sprawdzenia”, z podpowiedziami pytań zależnymi od typu materiału, logiem zapytań i szacunkiem kosztu. Odpowiedź walidowana jako JSON, jedna próba naprawy, potem zapis surowej odpowiedzi.
- Konfiguracja: `STUDIO_MODEL` (domyślnie `claude-sonnet-5-5`), `STUDIO_RESEARCH_MAX_SEARCHES`.

## 0.2.0 — 2026-12-13
- Edytor scenariusza w karcie filmu (zakładka „Scenariusz”), tworzony z szablonu zależnego od typu materiału.
- Szablon recenzji gry według schematu `game-review-planner`: sekcje 00–09, podpowiedzi do uzupełnienia, udział czasu, sekcje poza narracją.
- Karty argumentów (obserwacja → przykład → wniosek → gdzie to widać) z rodzajem (zaleta / problem / obserwacja), kolejnością i statusem ujęcia.
- Znaczniki `[do uzupełnienia]`, `[do sprawdzenia]`, `[do nagrania]` wstawiane przyciskiem i zbierane w panelu; lista ujęć budowana z kart argumentów i sekcji 08; automatyczna kontrola kompletności.
- Ściąga na nagranie (tylko sekcje mówione, puste podpowiedzi ukryte, wydruk / PDF) i eksport do Markdown.
- Szablon akcesoriów oparty na trzech materiałach autora (test, zestawienie, unboxing): format w metadanych, testy w codziennym użyciu, cena i opłacalność, ujawnienie źródła sprzętu (z automatyczną kontrolą), zapowiedź kolejnego materiału, checklista kompletu sprzętu przed nagraniem.
- Wstępny szablon felietonu (do dopracowania).

## 0.1.0 — 2026-12-13
- Studio: lokalna aplikacja webowa (FastAPI + SQLite + Jinja2), `uv run studio serve [--share]`.
- Filmy z typem materiału (recenzja gry, akcesorium / sprzęt, felieton) i polami zależnymi od typu.
- Tablica etapów z przeciąganiem (desktop) i wyborem etapu na karcie (telefon), filtr po typie.
- Stylistyka Pan Kubaka: logo w nagłówku, czerwień #f43130 z czernią, „naklejkowe” obrysy, font Fredoka, ikona awatara (favicon i ekran początkowy telefonu), tryb ciemny.
- Backlog pomysłów z priorytetami i szybkim dodawaniem; kalendarz publikacji z widokiem listy na telefonie.
