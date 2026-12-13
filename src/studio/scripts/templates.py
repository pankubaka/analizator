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
        "Unboxing i zawartość pudełka",
        "Zbliżenia na wykonanie i detale",
        "Akcesorium w użyciu (z konsolą / grą)",
        "Porównanie z alternatywą obok siebie",
        "Testy i pomiary (jeśli potrzebne)",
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
    provisional=True,
    sections=[
        SectionTemplate(
            key="00",
            title="Metadane i główna teza",
            task="Planowanie. Jedna teza: co ten sprzęt zmienia w graniu i dla kogo.",
            prompts=[
                "Producent i model",
                "Kompatybilność (konsole / PC)",
                "Cena (sklep, data sprawdzenia)",
                "Wersja firmware",
                "Jak długo testowane",
                "Skąd egzemplarz (zakup / od producenta)",
                "Sprzęt w jednym zdaniu",
                "Pytanie przewodnie",
                "Teza (robocza / ostateczna)",
            ],
            narrated=False,
        ),
        SectionTemplate(
            key="01",
            title="Hook",
            share="0–5%",
            task="Problem, który ten sprzęt ma rozwiązać, albo najbardziej zaskakująca obserwacja.",
            prompts=["Proponowane otwarcie", "Co obiecuje widzowi", "Materiał wideo na otwarcie"],
        ),
        SectionTemplate(
            key="02",
            title="Kontekst i cena",
            share="5–15%",
            task="Czym jest sprzęt, gdzie się plasuje cenowo, co obiecuje producent.",
            prompts=[
                "Czym jest",
                "Obietnice producenta",
                "Cena i pozycja na rynku",
                "Zawartość pudełka",
            ],
        ),
        SectionTemplate(
            key="03",
            title="Pierwsze wrażenia i wykonanie",
            share="15–30%",
            task="Materiały, ergonomia, jakość wykonania.",
            prompts=["Materiały i spasowanie", "Ergonomia / wygoda", "Waga i wymiary"],
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="04",
            title="Testy w praktyce",
            share="30–70%",
            task="Jak sprzęt sprawdza się w prawdziwym graniu. Pomiary oddzielone od wrażeń.",
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="05",
            title="Porównanie z alternatywami",
            share="70–85%",
            task="Na tle oryginału i konkurencji. Tylko sensowne porównania.",
            prompts=["Alternatywa 1", "Alternatywa 2", "Co wyróżnia ten model"],
            has_arguments=True,
            argument_hint=ARGUMENT_HINT,
        ),
        SectionTemplate(
            key="06",
            title="Dla kogo?",
            share="85–95%",
            task="Komu się opłaci, komu nie.",
            prompts=["Kto skorzysta", "Kto może się rozczarować", "Czy warto w tej cenie"],
        ),
        SectionTemplate(
            key="07",
            title="Werdykt",
            share="95–100%",
            task="Odpowiedź na pytanie z hooka.",
            prompts=[
                "Odpowiedź na pytanie z otwarcia",
                "Końcowa rekomendacja",
                "CTA (opcjonalnie)",
            ],
        ),
        *_PRODUCTION_SECTIONS,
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
