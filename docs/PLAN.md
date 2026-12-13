# Plan

Uzgodniony z właścicielem 13.12.2026. Analizator retencji (SPEC.md) jest dodatkiem na później.

1. **Tracker filmów i backlog** ✅ (v0.1.0)
   Typy materiałów (recenzja gry / akcesorium / felieton) z własnymi polami, etapy
   pomysł → research → scenariusz → nagrywanie → montaż → zaplanowany → opublikowany,
   tablica, backlog, kalendarz publikacji. Lokalny serwer na Macu, telefon przez Tailscale.
2. **Edytor scenariusza według schematu** ✅ (v0.2.0, szablon felietonu wstępny)
   Szablon per typ materiału. Recenzja gry: sekcje 00–09 ze skilla `game-review-planner`,
   argumenty jako karty (obserwacja, przykład, wniosek, materiał do montażu), znaczniki
   `[do uzupełnienia]` / `[do sprawdzenia]` / `[do nagrania]`, automatyczna lista ujęć,
   eksport ściągi na nagranie. Akcesoria: szablon z trzech materiałów właściciela. Felieton: wstępny, do ustalenia.
3. **Research podpięty pod film** ✅ (v0.3.0)
   Notatki, linki, pomiary, fakty (cena z datą, wersja gry, łatki) ze źródłem i statusem
   weryfikacji. Asystent Claude z wyszukiwaniem w sieci. Wpis z researchu można przypiąć do argumentu.
4. **Asystent scenariusza** ✅ (v0.4.0)
   Luźne notatki → konspekt według schematu, propozycje tezy i hooków, kontrola jakości.

Później: synchronizacja z YouTube (ID filmu jest już w modelu), analizator retencji (SPEC.md).
