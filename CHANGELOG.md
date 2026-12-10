# Changelog

## Etap 4 — Wzorce + TikTok

- `vra patterns` → `data/patterns.html`: zjawiska (tagi) w spadkach vs. w momentach trzymania (wzrosty/plateau) z udziałem i średnią stratą, typ hooka vs. strata w hooku i retencja po 3 s, cięcia na minutę w oknach spadków / trzymania / w całych materiałach, rozbicie na platformy i profile, lista materiałów z linkami do raportów.
- „Twoje reguły”: do 5 reguł od Claude (subskrypcja) na podstawie zagregowanych liczb, z pewnością i dowodem; poniżej 5 materiałów najwyżej 3 reguły z niską pewnością i uczciwą notką o próbie. Wynik w `patterns.json`, model woła się tylko, gdy statystyki się zmieniły.
- Po każdej analizie z diagnozą raport wzorców odświeża się sam; lista raportów ma do niego link. `--no-llm` (same statystyki), `--force`, `--show` (statystyki w terminalu).
- TikTok: oficjalne API (Display / Business) nie udostępnia krzywej retencji, tylko progi (2 s, 6 s, 25/50/100%) i średni czas dla reklamodawców, więc krzywa idzie ze screenshota z aplikacji jak na Instagramie: `--curve-image tiktok.png --platform tiktok`.
- Polskie nazwy tagów (`TAG_LABELS`) i odmiana liczebników w raportach.
- Folder na materiał: `vra analyze "data/input/Tytuł"` sam bierze wideo, screenshot (albo CSV/JSON z krzywą), tytuł i ID z nazwy folderu.
- Statystyki materiału: wyświetlenia, zasięg, polubienia, komentarze, udostępnienia, zapisania, reposty, nowi obserwujący, współczynnik pominięć, obejrzane w całości, czas oglądania, plus wskaźniki na wyświetlenie i porównanie „wyżej/niżej niż zwykle” z Instagrama. Źródła: YouTube Data/Analytics API, screenshoty statystyk w folderze materiału (Claude sam rozpoznaje, który screenshot to wykres retencji, a który statystyki; cache w `screens.json`), `stats.txt` (`wyświetlenia: 12,3 tys.`, `hit: tak`), `--stats-image`, `--stats-file`.
- Statystyki trafiają do diagnoz, raportu (pasek pod kluczowymi liczbami), listy raportów i wzorców: hit = `hit: tak` albo ≥ 1,5× mediana wyświetleń na platformie; sekcja „Co odróżnia hity od reszty” i reguły ważone hitami.
- Styl materiału (`content_style` w podsumowaniu: gadająca głowa, gameplay, recenzja, scenka, inspiracyjna na muzyce z trendu, poradnik, unboxing): wzorce grupują po stylu, a reguły mają podany styl i nie przenoszą wzorców jednego stylu na inny. Stare podsumowania liczą się ponownie przy kolejnym `analyze`.
- Wykres „Retencja w czasie” na stronie wzorców każdej platformy (średnia i po 3 s według daty publikacji). Data: YouTube z API, Instagram ze screenshota (jeśli widać) albo `data: RRRR-MM-DD` w stats.txt.
- Wzorce osobno dla każdej platformy (`data/patterns-youtube.html`, `patterns-instagram.html`…): statystyki, hity i reguły AI nie mieszają widowni YouTube'a z rolkami. Lista raportów ma filtr platform.
- Miniaturki na liście raportów (`thumb.jpg`: oficjalna z YouTube'a albo klatka z ~1 s).
- Baza hooków twórcy (`~/.vra/hooks.md`, `VRA_HOOKS_FILE`): diagnoza hooka daje 3 alternatywne otwarcia, najpierw dopasowane z bazy; zmiana bazy przelicza hook. Liczby udostępnień, repostów i zapisań na liście raportów i we wzorcach.
- Plansza końcowa w plikach pobranych z Instagrama/TikToka: gdy plik jest wyraźnie dłuższy niż oś wykresu, analizator znajduje moment przyciemnienia (spadek jasności ≥ 30% w okolicy końca osi), analizuje tylko rolkę (`video_trimmed.mp4`) i zapisuje ostrzeżenie w raporcie.

## Etap 3 — Instagram (screenshot) + Facebook

- `--curve-image`: odczyt krzywej retencji ze screenshota przez Claude vision (backend z `VRA_LLM_BACKEND`, domyślnie subskrypcja), JSON walidowany przez pydantic, cache w `curve_image.json`, kopia obrazka `curve_source.*`; screenshoty HEIC z iPhone'a konwertowane do PNG (sips, poza macOS ffmpeg).
- Kontrola odczytu: start 80–120%, brak wzrostów > 3 pp, ≥ 10 punktów, średni czas oglądania z pola pod krzywą vs. `--avg-watch-time` albo metryka z IG API (±25%).
- `--facebook <VIDEO_ID>`: krzywa rolki (`post_video_retention_graph`, zapasowo `total_video_retention_graph`) i metadane z Graph API przez httpx.
- `--instagram <MEDIA_ID>`: metryki rolki (wyświetlenia, zasięg, zapisania, udostępnienia, średni i łączny czas oglądania).
- Raport: metryki platformy w kluczowych liczbach, rozwijana sekcja z odczytaną krzywą nałożoną na screenshot i ostrzeżeniami kontroli.
- Raport otwiera się sam w przeglądarce po analizie (`--no-open` albo `VRA_OPEN_REPORTS=0` wyłącza). `data/index.html` z listą wszystkich analiz (tytuł, platforma, średnia retencja, retencja po 3 s, jedno zdanie podsumowania, wyszukiwarka) odświeża się po każdej analizie; raport ma link powrotny. `vra open [ID]` otwiera listę albo raport.
- Szablony HTML escapują treść (tytuły z API, odpowiedzi modelu).

## Etap 2 — YouTube + diagnoza + raport (MVP)

- `vra auth youtube`: OAuth (Analytics + Data API), token w `~/.vra/youtube_token.json`.
- `vra analyze --youtube <ID> --file master.mp4`: krzywa (`audienceWatchRatio`, `relativeRetentionPerformance`) i metadane (tytuł, długość, data publikacji) z API; z `--curve-file` krzywa z pliku, a metadane z API, jeśli jest token.
- Paczki kontekstu per zdarzenie: krzywa w oknie, do 10 klatek, transkrypcja okna + 15 s wcześniej, OCR, montaż (okno vs. film), audio, profil kanału (`--profile`), plateau jako kontrprzykład.
- Diagnoza Claude (`VRA_MODEL`, `VRA_EFFORT`): hook, każde zdarzenie, podsumowanie; odpowiedzi jako JSON walidowany przez pydantic (structured outputs), jedna próba naprawy, potem surowa odpowiedź + ostrzeżenie; server-side fallback przy odmowie; cache promptu systemowego; koszt w USD per wywołanie.
- Backend diagnoz `claude-code` (domyślny): `claude -p` bez narzędzi, z własnym promptem systemowym, klatkami przez stream-json i `--json-schema`, w ramach subskrypcji Claude (klucze API usuwane ze środowiska). `VRA_LLM_BACKEND=api` przełącza na Anthropic API.
- `--dry-run` buduje paczki i pokazuje szacunkowy koszt bez wywołań; `--no-llm` pomija diagnozę; bez klucza API raport powstaje bez diagnoz.
- Cache diagnoz per zdarzenie w `diagnoses.json`: ponowne uruchomienie woła model tylko dla brakujących.
- Raport HTML `data/<id>/report.html`: kluczowe liczby, krzywa SVG z klikalnymi zdarzeniami, karty z miniaturami, cytatem, hipotezami, poprawkami i tagami, sekcja hooka, podsumowanie, koszt. `vra report <id>` generuje go ponownie.
- Raport w dwóch warstwach: na górze krótkie podsumowanie (jedno zdanie, 3 wnioski, 3 poprawki z czasem), zdarzenia jako zwijane wiersze z jedną notką; klatki, hipotezy i pełne podsumowanie po rozwinięciu. Podsumowanie z pamięci podręcznej w starym schemacie liczy się ponownie.
- SQLite `data/vra.sqlite` (videos, curves, metrics, events, diagnoses, tags) pod `vra patterns`.
- Poprawki: brakujące okna klatek dociągane, gdy krzywa pojawi się po pierwszej analizie samego wideo; klatki przy samym końcu pliku nie wywalają analizy.

## Etap 1 — Media + krzywa offline

- `vra analyze --file <wideo> --curve-file <krzywa.json|csv>` działa bez żadnego API.
- Krzywa: wczytywanie JSON/CSV (sekundy albo pozycje względne, ułamki albo procenty), siatka 1 s (rolki 0,25 s), wygładzanie Savitzky–Golay, pochodna.
- Detekcja zdarzeń: hook (retencja w punktach kontrolnych), spadki (nachylenie > k × mediana i strata ponad normalny odpływ ≥ próg, z uwzględnieniem szumu), wzrosty, plateau, końcówka; limit top N; flaga `underperforms` z `relative_performance`.
- Media: ffprobe, klatki co 1 s (rolki 0,5 s) + gęste klatki w oknach zdarzeń (768 px, JPEG), cięcia (PySceneDetect), transkrypcja faster-whisper ze słowami, OCR (RapidOCR), poziom audio (RMS, cisza, skoki głośności).
- Import eksportu z YouTube Studio (tryb zaawansowany → Utrzymanie uwagi odbiorców → `Wszystkie.csv`, nagłówki PL i EN).
- Transkrypcja dekoduje audio systemowym ffmpeg (faster-whisper 1.2 nie działa z PyAV ≥ 15 przy własnym dekodowaniu).
- `tests/sample.py` działa też z ffmpeg bez filtra `drawtext` (domyślny ffmpeg z Homebrew).
- Cache: każdy krok zapisuje plik w `data/<id>/` i jest pomijany przy ponownym uruchomieniu (`--force` wymusza przeliczenie, `--skip` pomija kroki).

## Etap 0 — Szkielet

- Projekt uv, CLI Typer (`vra --help`), konfiguracja pydantic-settings + `.env.example`, ruff, pytest.
