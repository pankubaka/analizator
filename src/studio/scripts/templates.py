"""Script templates per content type.

The game review template follows Kuba's "game-review-planner" outline: fixed section order,
bullet prompts to fill, and argument cards (observation, example, conclusion, footage) in the
sections where key observations live.
"""

from dataclasses import dataclass, field

from studio.models import ContentType


@dataclass(frozen=True)
class SectionTemplate:
    key: str
    title: str
    task: str
    prompts: list[str] = field(default_factory=list)
    share: str | None = None  # rough share of video runtime, e.g. "0–5%"
    has_arguments: bool = False
    narrated: bool = True  # False: planning/production only, not said on camera
    argument_hint: str | None = None

    def initial_body(self) -> str:
        return "\n".join(f"- {p}: " for p in self.prompts)


@dataclass(frozen=True)
class ScriptTemplate:
    key: str
    name: str
    provisional: bool
    sections: list[SectionTemplate]

    def section(self, key: str) -> SectionTemplate | None:
        return next((s for s in self.sections if s.key == key), None)


SHOTLIST_DEFAULTS: dict[ContentType, list[str]] = {
    ContentType.GAME_REVIEW: [
        "Gameplay ilustrujący zalety",
        "Gameplay ilustrujący wady",
        "Charakterystyczne momenty rozgrywki",
        "Porównania trybów graficznych / platform (jeśli potrzebne)",
        "Testy wydajności i pomiary (jeśli potrzebne)",
        "Przebitki konsoli / kontrolera",
        "Materiał na miniaturę",
        "Fragmenty do Reels, TikToka i Shorts (opcjonalnie)",
    ],
    ContentType.ACCESSORY: [
        "Unboxing i zawartość zestawu",
        "Zbliżenia na wykonanie i detale",
        "Zakładanie / montaż krok po kroku",
        "Akcesorium w prawdziwym użyciu (plecak, podróż, granie w handheldzie)",
        "Wady pokazane na ekranie (rysy, luzy, zablokowane porty / nóżka)",
        "Porównanie obok standardowej wersji / alternatywy",
        "Plansza z linkiem do wcześniejszego materiału (jeśli nawiązujesz)",
        "Materiał na miniaturę",
        "Fragmenty do Reels, TikToka i Shorts (opcjonalnie)",
    ],
    ContentType.OPINION: [
        "Ilustracje do argumentów (gameplay, zrzuty, nagłówki)",
        "Gadająca głowa / ujęcia autora",
        "Materiał na miniaturę",
        "Fragmenty do Reels, TikToka i Shorts (opcjonalnie)",
    ],
}

_PRODUCTION_SECTIONS = [
    SectionTemplate(
        key="08",
        title="Materiały do nagrania i montażu",
        task="Lista ujęć. Pozycje z kart argumentów dopisują się automatycznie.",
        narrated=False,
    ),
    SectionTemplate(
        key="09",
        title="Rzeczy do sprawdzenia przed nagraniem",
        task="Braki, pomiary i pytania, które trzeba zamknąć przed kamerą.",
        prompts=[
            "Brakujące informacje i ich źródła",
            "Pomiary do wykonania",
            "Pytania do autora",
            "Argumenty wymagające ponownego testu",
        ],
        narrated=False,
    ),
]

_PRODUCTION_SECTIONS_ACCESSORY = [
    _PRODUCTION_SECTIONS[0],
    SectionTemplate(
        key="09",
        title="Rzeczy do sprawdzenia przed nagraniem",
        task="Braki, pomiary i komplet sprzętu, zanim włączysz kamerę.",
        prompts=[
            "Komplet sprzętu na planie (wszystkie nakładki, części z zestawu, druga konsola)",
            "Nazwy wariantów i modeli spisane",
            "Cena w PLN sprawdzona",
            "Brakujące informacje i ich źródła",
            "Argumenty wymagające ponownego testu",
        ],
        narrated=False,
    ),
]

ARGUMENT_HINT = (
    "Każda istotna obserwacja jako karta: obserwacja → przykład → wniosek → gdzie to widać."
)

GAME_REVIEW = ScriptTemplate(
    key="game_review",
    name="Recenzja gry",
    provisional=False,
    sections=[
        SectionTemplate(
            key="00",
            title="Metadane i główna teza",
            task="Planowanie, nie mówisz tego przed kamerą. Jedna teza spina argumenty i werdykt.",
            prompts=[
                "Platforma",
                "Czas spędzony w grze",
                "Stopień ukończenia",
                "Cena (rynek, data sprawdzenia)",
                "Testowana wersja gry / aktualizacja",
                "Etap przygotowania recenzji",
                "Gra w jednym zdaniu",
                "Największe zaskoczenie / główny konflikt",
                "Co widz ma zrozumieć po obejrzeniu materiału",
                "Pytanie przewodnie",
                "Teza (robocza / ostateczna)",
            ],
            narrated=False,
        ),
        SectionTemplate(
            key="01",
            title="Hook",
            share="0–5%",
            task="Zaciekawić głównym konfliktem, obserwacją lub pytaniem. Można pełnym zdaniem.",
            prompts=[
                "Proponowane otwarcie (gotowe zdanie lub dwa)",
                "Co obiecuje widzowi",
                "Materiał wideo na otwarcie",
            ],
        ),
        SectionTemplate(
            key="02",
            title="Kontekst",
            share="5–15%",
            task="Czym jest gra, oczekiwania i perspektywa autora.",
            prompts=[
                "Czym jest ta gra",
                "Oczekiwania przed premierą / obietnice twórców",
                "Moje doświadczenia z serią lub gatunkiem",
                "Co wyróżnia grę na tle innych",
                "Przejście do rozgrywki (opcjonalnie gotowe zdanie)",
            ],
        ),
        SectionTemplate(
            key="03",
            title="Doświadczenie z rozgrywki",
            share="15–35%",
            task="Jak wygląda granie i co motywuje do dalszej zabawy.",
            prompts=[
                "Główna pętla rozgrywki – co robimy przez większość czasu",
                "Pierwsze wrażenia",
                "Jak gra zmienia się po kilku godzinach",
                "Co motywuje do dalszego grania",
                "Jakie emocje wywołuje",
            ],
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="04",
            title="Właściwa analiza",
            share="35–65%",
            task=(
                "Najważniejsze zalety i problemy. Wybierz tylko kategorie, które wpływają na ocenę "
                "(fabuła, świat, mechaniki, trudność, powtarzalność, długość, oprawa)."
            ),
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="05",
            title="Aspekty techniczne",
            share="65–85%",
            task=(
                "Wpływ technikaliów na granie. Oddzielaj tryb przenośny od docka, deklarowane FPS "
                "od pomiarów i od wrażeń. Nie podawaj liczb bez pomiaru."
            ),
            prompts=[
                "Płynność animacji i stabilność klatek",
                "Jakość obrazu, rozdzielczość i czytelność",
                "Stabilność gry i błędy",
                "Sterowanie i responsywność",
                "Czasy ładowania",
                "Dźwięk (jeżeli istotny)",
                "Tryb przenośny",
                "Tryb stacjonarny",
                "Funkcje specyficzne dla platformy",
                "Wpływ kompromisów technicznych na przyjemność z grania",
            ],
            has_arguments=True,
            argument_hint=(
                "Przy najważniejszych punktach: obserwacja → przykład/pomiar → wniosek → "
                "gdzie to widać."
            ),
        ),
        SectionTemplate(
            key="06",
            title="Dla kogo jest ta gra?",
            share="85–95%",
            task="Odbiorcy i opłacalność zakupu.",
            prompts=[
                "Kto będzie się dobrze bawił",
                "Kto może się rozczarować",
                "Czy warto kupić grę w pełnej cenie / poczekać na promocję",
                "Czy warto wybrać tę wersję gry",
                "Alternatywy (tylko jeśli sensowne i uzasadnione)",
                "Czy autor sam chciałby do niej wrócić",
            ],
        ),
        SectionTemplate(
            key="07",
            title="Werdykt",
            share="95–100%",
            task=(
                "Odpowiedz na pytanie z hooka i domknij tezę. "
                "Bez oceny liczbowej, chyba że jej używasz."
            ),
            prompts=[
                "Odpowiedź na pytanie z otwarcia",
                "Najważniejszy wniosek",
                "Końcowa rekomendacja (można pełnym zdaniem)",
                "CTA (opcjonalnie)",
            ],
        ),
        *_PRODUCTION_SECTIONS,
    ],
)

ACCESSORY = ScriptTemplate(
    key="accessory",
    name="Akcesorium / sprzęt",
    provisional=False,
    sections=[
        SectionTemplate(
            key="00",
            title="Metadane i główna teza",
            task=(
                "Planowanie. Format: test jednego produktu, zestawienie kilku albo unboxing. "
                "Jedna teza: jaki problem z konsolą to rozwiązuje i dla kogo."
            ),
            prompts=[
                "Format (test / zestawienie / unboxing)",
                "Produkt(y): producent i model",
                "Kompatybilność (Switch 2 / Switch / inne)",
                "Cena w PLN i gdzie kupić (sklep, data sprawdzenia)",
                "Skąd egzemplarz (zakup własny / od producenta do testów)",
                "Współpraca: sponsorowany? wgląd w materiał? linki afiliacyjne?",
                "Jak długo i jak używany (podróże, plecak, granie w handheldzie)",
                "Problem z konsolą, który to rozwiązuje",
                "Pytanie przewodnie",
                "Teza (robocza / ostateczna)",
            ],
            narrated=False,
        ),
        SectionTemplate(
            key="01",
            title="Hook",
            share="0–5%",
            task=(
                "Problem albo pytanie, które zna każdy posiadacz konsoli (przenośność, "
                "wygoda w handheldzie), albo emocja przy nowości. Potem obietnica materiału."
            ),
            prompts=[
                "Problem / pytanie na otwarcie",
                "Co obiecuje widzowi",
                "Materiał wideo na otwarcie",
            ],
        ),
        SectionTemplate(
            key="02",
            title="Kontekst i zestaw",
            share="5–15%",
            task=(
                "Czym jest produkt i marka, skąd go masz, co jest w pudełku. "
                "W zestawieniu: zastrzeżenie, co testowałeś, a czego nie."
            ),
            prompts=[
                "Czym jest produkt / marka",
                "Nawiązanie do wcześniejszego materiału (plansza w rogu)",
                "Skąd egzemplarz, powiedziane wprost",
                "Zawartość zestawu",
                "Co testowałem, a czego nie (zestawienie)",
            ],
        ),
        SectionTemplate(
            key="03",
            title="Wykonanie i pierwsze wrażenia",
            share="15–30%",
            task=(
                "Materiały, spasowanie, wygląd, zakładanie i zdejmowanie. "
                "W unboxingu: detale i smaczki każdego elementu, porównanie ze standardową wersją."
            ),
            prompts=[
                "Materiały i jakość wykonania",
                "Zakładanie / montaż na konsoli",
                "Wygląd i detale",
            ],
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="04",
            title="Testy w codziennym użyciu",
            share="30–70%",
            task=(
                "Prawdziwe sytuacje: plecak, podróż, długie granie. Stabilność, odporność na "
                "rysy, dostęp do nóżki i portów, wyjmowanie Joy-Conów, funkcje specjalne. "
                "W zestawieniu zacznij każdą kartę od nazwy produktu."
            ),
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="05",
            title="Porównanie z alternatywami",
            share="70–80%",
            task="Na tle oryginału i innych rozwiązań, które testowałeś. Tylko uczciwe porównania.",
            prompts=["Alternatywa 1", "Alternatywa 2", "Co wyróżnia ten produkt"],
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="06",
            title="Cena i dla kogo",
            share="80–90%",
            task="Czy cena jest uczciwa za to, co dostajesz, i komu się to opłaci.",
            prompts=[
                "Cena i ocena opłacalności",
                "Kto skorzysta",
                "Kto może się rozczarować",
                "Na co czekam w następnej wersji",
            ],
        ),
        SectionTemplate(
            key="07",
            title="Werdykt i zakończenie",
            share="90–100%",
            task=(
                "Odpowiedź na pytanie z hooka, Twój wybór, ujawnienie współpracy, "
                "zapowiedź kolejnego materiału i pytanie do widzów."
            ),
            prompts=[
                "Odpowiedź na pytanie z otwarcia",
                "Mój wybór / końcowa rekomendacja",
                "Ujawnienie (sprzęt do testów, bez wglądu, bez prowizji / kupione samodzielnie)",
                "Zapowiedź kolejnego materiału",
                "Pytanie do widzów (CTA)",
            ],
        ),
        *_PRODUCTION_SECTIONS_ACCESSORY,
    ],
)

OPINION = ScriptTemplate(
    key="opinion",
    name="Felieton",
    provisional=True,
    sections=[
        SectionTemplate(
            key="00",
            title="Teza i plan",
            task="Planowanie. Jedno zdanie tezy i co widz ma z tego wynieść.",
            prompts=["Temat", "Teza w jednym zdaniu", "Dlaczego teraz", "Co widz ma zrozumieć"],
            narrated=False,
        ),
        SectionTemplate(
            key="01",
            title="Hook",
            share="0–5%",
            task="Prowokujące pytanie albo obserwacja, z której wynika teza.",
            prompts=["Proponowane otwarcie", "Co obiecuje widzowi"],
        ),
        SectionTemplate(
            key="02",
            title="Kontekst",
            share="5–15%",
            task="Co się wydarzyło, skąd temat.",
            prompts=["Tło", "Fakty i źródła"],
        ),
        SectionTemplate(
            key="03",
            title="Argumenty",
            share="15–60%",
            task="Najmocniejsze argumenty za tezą.",
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="04",
            title="Kontrargumenty",
            share="60–80%",
            task="Uczciwie: co przemawia przeciw i dlaczego teza mimo to się broni (albo nie).",
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="07",
            title="Wniosek",
            share="80–100%",
            task="Domknij tezę i odpowiedz na pytanie z hooka.",
            prompts=[
                "Odpowiedź na pytanie z otwarcia",
                "Najważniejszy wniosek",
                "CTA (opcjonalnie)",
            ],
        ),
        *_PRODUCTION_SECTIONS,
    ],
)

TEMPLATES: dict[ContentType, ScriptTemplate] = {
    ContentType.GAME_REVIEW: GAME_REVIEW,
    ContentType.ACCESSORY: ACCESSORY,
    ContentType.OPINION: OPINION,
}


def template_for(content_type: ContentType) -> ScriptTemplate:
    return TEMPLATES[content_type]
