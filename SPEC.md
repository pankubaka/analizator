# SPEC — Video Retention Analyzer (VRA)

## 1. Cel

Dla danego materiału wideo (film YouTube, rolka IG/FB/TikTok) automatycznie odpowiedzieć na trzy pytania:

1. **Gdzie** widzowie odpadają (i gdzie wracają / przewijają)?
2. **Co** się wtedy dzieje w filmie (obraz, mowa, tekst na ekranie, montaż, dźwięk)?
3. **Co zmienić** — w tym materiale (jeśli to jeszcze możliwe) i w kolejnych?

A po kilkunastu materiałach: **jakie wzorce** powtarzają się między filmami.

### Poza zakresem (na razie)
- Edycja wideo / automatyczny montaż poprawek.
- Analiza konkurencji (cudze filmy nie mają dostępnej krzywej retencji).
- Webowy dashboard z kontami użytkowników — to narzędzie lokalne, jedna osoba.
- Prognozowanie wyników przed publikacją (możliwe później na bazie wzorców).

## 2. Źródła danych

| Platforma | Krzywa retencji | Sposób | Uwagi |
|---|---|---|---|
| YouTube | ✅ ~100 punktów | YouTube Analytics API v2 `reports.query`: `dimensions=elapsedVideoTimeRatio`, `metrics=audienceWatchRatio,relativeRetentionPerformance`, `filters=video==ID` | OAuth, scope `yt-analytics.readonly` + `youtube.readonly`. Dodatkowo z Data API: tytuł, długość, data publikacji. Opcjonalnie filtr `audienceType` (organic vs. reklama). |
| Facebook Reels | ✅ | Graph API `/{video-id}/video_insights`, metryka grafu retencji | Token strony. Przydatne też dla rolek IG crosspostowanych na FB. |
| Instagram Reels | ❌ w API | Screenshot wykresu z aplikacji → `curve_from_image.py` (Claude vision odczytuje osie i punkty, zwraca JSON) | Z API bierzemy metryki zbiorcze (`ig_reels_avg_watch_time`, views, reach, saves, shares) do kontekstu i do kontroli spójności odczytu. |
| TikTok | ❌ w API | Screenshot wykresu z aplikacji → `curve_from_image.py`, jak IG | Sprawdzone w etapie 4: Display/Business API dają tylko progi (2 s, 6 s, 25/50/100%), bez krzywej. |

**Plik wideo**: zawsze lokalny (`--file`), najlepiej master z montażu. Opcjonalnie dla własnych filmów YT: pobranie przez yt-dlp (`--download`), tylko jeśli brak pliku.

## 3. Pipeline

### 3.1 Krzywa
- Normalizacja do `RetentionCurve(t_seconds[], retention[], source, duration)`; interpolacja do siatki 1 s (dla rolek 0,25 s).
- Wygładzenie Savitzky–Golay (okno zależne od długości filmu), pochodna `dR/dt`.

### 3.2 Wykrywanie zdarzeń (`curve/detect.py`)
- **Hook**: retencja w 3 s, 10 s, 30 s (dla rolek: 1 s, 3 s, 50% długości) + spadek w pierwszych 30 s / 15% filmu.
- **Spadek (drop)**: odcinek, gdzie nachylenie < `k × mediana nachylenia` (domyślnie `k=2`, liczona poza hookiem) **i** łączna strata ≥ `min_drop_pp` (domyślnie 2 p.p. dla filmów, 4 p.p. dla rolek). Sąsiednie odcinki łączone.
- **Wzrost (spike)**: dodatnia pochodna → przewijanie do tego momentu / powtórki. Też zdarzenie do analizy („co tu jest takiego, że ludzie wracają?”).
- **Plateau**: długie odcinki bardzo płaskie = to, co działa (materiał porównawczy dla LLM).
- **Końcówka**: spadek przed końcem (outro / end screen) raportowany osobno, nie mieszany ze spadkami w treści.
- YouTube: dodatkowo `relativeRetentionPerformance` — oznacz momenty, gdzie wypadasz wyraźnie gorzej od podobnych filmów.
- Limit: top N zdarzeń wg wielkości (domyślnie 8 dla filmu, 4 dla rolki).

### 3.3 Indeks mediów
- `ffprobe`: długość, fps, rozdzielczość, orientacja.
- Klatki: co 1 s (rolki: co 0,5 s) do indeksu OCR/miniatur; w oknach zdarzeń gęściej (co 0,5 s / 0,25 s).
- Cięcia (PySceneDetect) → średnia długość ujęcia globalnie i w każdym oknie.
- Transkrypcja faster-whisper ze słowami i timestampami; język auto (zwykle PL).
- OCR tekstu na ekranie (napisy, plansze, CTA).
- Audio: RMS w oknach 0,5 s, wykrywanie ciszy, nagłe zmiany głośności.

### 3.4 Paczka kontekstu na zdarzenie (`analysis/context.py`)
Dla każdego zdarzenia (okno domyślnie ±5 s, rolki ±2 s):
- wartości krzywej w oknie + strata w p.p. + porównanie z medianą,
- 6–10 klatek (768 px) z timestampami,
- transkrypcja okna + 15 s wcześniej (kontekst, co zostało obiecane / zapowiedziane),
- tekst z OCR, liczba cięć i średnia długość ujęcia w oknie vs. cały film, poziom audio,
- metadane: tytuł, platforma, długość, profil kanału (`config/profiles/*.yaml`: kto ogląda, jaki ton, cel materiału).

### 3.5 Diagnoza (LLM)
Trzy rodzaje wywołań:
1. **Hook** — pierwsze 30 s (rolki: 3–5 s): obietnica vs. tytuł/miniatura (tytuł z API), tempo, pierwszy kadr, pierwsze zdanie.
2. **Zdarzenie** — per spadek/wzrost/plateau. Schemat odpowiedzi:
   ```json
   {
     "event_id": "drop_03",
     "what_happens": "krótki opis sytuacji w filmie",
     "hypotheses": [
       {"cause": "…", "confidence": "low|medium|high",
        "evidence": ["02:14 — 9 s statycznego ujęcia bez cięcia", "cytat: '…'"]}
     ],
     "fix_this_video": "co można zmienić w tym materiale (np. przyciąć 02:10–02:19)",
     "fix_next_time": "reguła na przyszłość",
     "tags": ["static_shot", "long_explanation", "sponsor", "broken_promise", "audio_dip", "…"]
   }
   ```
   Tagi z zamkniętej listy (w `prompts.py`, rozszerzalnej) — potrzebne do analizy wzorców.
3. **Podsumowanie** — 3 najważniejsze wnioski + priorytetowa lista poprawek.

Zasady promptu: odpowiedź po polsku, każda hipoteza z dowodem z dostarczonych danych, wolno napisać „brak wyraźnej przyczyny w materiale” (np. spadek wynika z naturalnego odpływu albo z czynników zewnętrznych). Plateau podawane jako kontrprzykład: „tu ludzie zostają — czym różni się od miejsc spadku?”.

### 3.6 Raport HTML
- Nagłówek: tytuł, platforma, długość, kluczowe liczby (retencja 3/10/30 s, średni % obejrzenia, avg watch time).
- Interaktywna krzywa z zaznaczonymi zdarzeniami (kliknięcie → przewinięcie do karty zdarzenia).
- Karta zdarzenia: pasek miniatur z timestampami, cytat z transkrypcji, diagnoza, poprawki, tagi, confidence.
- Sekcja hooka, sekcja podsumowania, koszt analizy (tokeny/USD).
- Pojedynczy plik, otwiera się offline (oprócz ewentualnej biblioteki wykresów z CDN).

### 3.7 Wzorce (`vra patterns`)
- SQL na bazie: częstość tagów w spadkach vs. plateau, średnia strata na tag, retencja hooka vs. typ hooka, długość ujęć vs. nachylenie krzywej, rozbicie na platformy i profile.
- Opcjonalnie wywołanie LLM na zagregowanych statystykach → „Twoje 5 reguł” w raporcie HTML.

## 4. Model danych (SQLite)

- `videos(id, platform, external_id, title, duration_s, published_at, profile, file_path, created_at)`
- `curves(video_id, source, t_s, retention, relative_performance)`
- `metrics(video_id, name, value)` — metryki zbiorcze (avg watch time, views…)
- `events(id, video_id, kind[hook|drop|spike|plateau|ending], t_start, t_end, loss_pp, slope_ratio)`
- `diagnoses(event_id, json, model, input_tokens, output_tokens, cost_usd, created_at)`
- `tags(event_id, tag)`

## 5. Etapy i kryteria odbioru

### Etap 0 — Szkielet
uv, Typer, config, `.env.example`, ruff, pytest, struktura katalogów, `vra --help`.
**Gotowe gdy:** `uv run vra --help` i `uv run pytest` działają.

### Etap 1 — Media + krzywa offline
`media/*`, `curve/*` na pliku wideo i krzywej z pliku JSON/CSV (`--curve-file`) — bez żadnego API.
**Gotowe gdy:** dla przykładowego filmu powstają `frames/`, `transcript.json`, `scenes.json`, `ocr.json`, `audio.json`, `events.json`; testy jednostkowe detekcji na syntetycznych krzywych (znany spadek w znanym miejscu jest wykrywany, szum nie).

### Etap 2 — YouTube + diagnoza + raport (MVP)
OAuth YouTube, pobranie krzywej i metadanych, paczki kontekstu, wywołania Claude, raport HTML, zapis do SQLite, `--dry-run` z szacunkiem kosztu.
**Gotowe gdy:** `vra analyze --youtube <ID> --file master.mp4` daje raport HTML z krzywą, ≥3 zdarzeniami z diagnozą i sekcją hooka; ponowne uruchomienie korzysta z cache i nie transkrybuje drugi raz.

### Etap 3 — Instagram (screenshot) + Facebook
`curve_from_image.py`: obrazek → JSON punktów krzywej; walidacja (monotoniczność poza wzrostami, start ~100%, zgodność z `ig_reels_avg_watch_time` w granicach tolerancji). FB z Graph API. Profil „rolka”: gęstsze klatki, krótsze okna, inne progi.
**Gotowe gdy:** rolka IG analizowana jednym screenshotem + plikiem; odczytana krzywa nałożona na screenshot w raporcie do wizualnej kontroli.

### Etap 4 — Wzorce + TikTok
`vra patterns`, raport zbiorczy; weryfikacja możliwości TikTok API, w razie braku krzywej — ścieżka screenshot.

### Etap 5 (opcjonalnie) — Wygoda
Batch (`vra analyze-channel --last 10`), obserwowanie folderu z eksportami, porównanie dwóch wersji tego samego materiału (np. rolka vs. jej przycięta wersja).

## 6. Konfiguracja (`.env`)

```
ANTHROPIC_API_KEY=
VRA_MODEL=claude-sonnet-5-5
VRA_DATA_DIR=./data
VRA_WHISPER_MODEL=large-v3
VRA_WHISPER_DEVICE=auto
GOOGLE_CLIENT_SECRETS=~/.vra/client_secret.json
META_ACCESS_TOKEN=
META_IG_USER_ID=
META_PAGE_ID=
```

Profile kanałów w `config/profiles/<nazwa>.yaml`:
```yaml
name: kanal-nintendo
platforms: [youtube, instagram]
audience: "…kto ogląda, w jakim wieku, czego szuka"
tone: "…"
goals: ["retencja do końca", "subskrypcje"]
notes: "…stałe elementy formatu, np. sponsor po 1. minucie"
```

## 7. Otwarte kwestie
- Czy krzywa FB dla rolek crosspostowanych z IG jest wystarczająco zbliżona do IG, żeby zastąpić screenshot? (sprawdzić na kilku rolkach w etapie 3)
- Próg `k` i `min_drop_pp` — kalibracja na 5–10 prawdziwych filmach po etapie 2.
- Czy potrzebna separacja muzyka/mowa w audio (np. demucs), czy RMS + transkrypcja wystarczą.
