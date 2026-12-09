# Changelog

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
