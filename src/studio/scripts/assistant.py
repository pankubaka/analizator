"""Script assistant: notes -> outline, thesis and hook proposals, quality check.

Claude only proposes. Nothing lands in the script until Kuba accepts it on the preview page.
Rules follow Kuba's "game-review-planner" skill: keep the author's opinions, invent no facts,
mark gaps with [do uzupełnienia] / [do sprawdzenia] / [do nagrania].
"""

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel
from sqlmodel import Session, col, select

from studio import llm
from studio.config import Settings
from studio.models import (
    Argument,
    AssistantMode,
    AssistantRun,
    ContentType,
    ResearchItem,
    ResearchStatus,
    Tone,
    Video,
    utcnow,
)
from studio.research.assistant import video_context
from studio.scripts import service as scripts
from studio.scripts.templates import ScriptTemplate, template_for

# --- answers -------------------------------------------------------------------


class ProposedSection(BaseModel):
    key: str
    body: str


class ProposedArgument(BaseModel):
    section_key: str
    tone: Literal["plus", "minus", "neutral"] = "neutral"
    observation: str
    example: str = ""
    conclusion: str = ""
    footage: str = ""


class OutlineAnswer(BaseModel):
    sections: list[ProposedSection] = []
    arguments: list[ProposedArgument] = []
    questions: list[str] = []


class ThesisOption(BaseModel):
    thesis: str
    guiding_question: str = ""
    why: str = ""


class HookOption(BaseModel):
    direction: str
    text: str
    promise: str = ""
    footage: str = ""
    payoff: str = ""  # how the verdict closes this hook


class HooksAnswer(BaseModel):
    theses: list[ThesisOption] = []
    hooks: list[HookOption] = []


class QAItem(BaseModel):
    criterion: str
    ok: bool
    comment: str = ""
    section_key: str | None = None


class QAAnswer(BaseModel):
    items: list[QAItem] = []
    summary: str = ""


class ThumbnailConcept(BaseModel):
    name: str  # 2-4 words, e.g. "Rozmyty handheld"
    composition: str  # where things are: left/right, foreground/background
    main_visual: str  # the one image that carries the thumbnail
    text: str = ""  # on-thumbnail text, max ~4 words, may be empty
    face: str = ""  # Kuba's expression / gesture, or empty when no face
    colors: str = ""
    footage: str = ""  # what to shoot or capture for it
    why: str = ""  # how it connects to the hook and thesis


class ThumbnailAnswer(BaseModel):
    concepts: list[ThumbnailConcept] = []
    tips: list[str] = []


class TitleOption(BaseModel):
    title: str
    angle: str  # 2-4 words: what makes this variant different
    why: str = ""
    thumbnail: str = ""  # which thumbnail concept / idea it pairs with


class TitlesAnswer(BaseModel):
    titles: list[TitleOption] = []
    tips: list[str] = []


ANSWER_MODELS: dict[AssistantMode, type[BaseModel]] = {
    AssistantMode.OUTLINE: OutlineAnswer,
    AssistantMode.HOOKS: HooksAnswer,
    AssistantMode.QA: QAAnswer,
    AssistantMode.THUMBNAIL: ThumbnailAnswer,
    AssistantMode.TITLES: TitlesAnswer,
}

# --- prompts -------------------------------------------------------------------

BASE_RULES = """\
Jesteś redaktorem wspierającym autora polskiego kanału YouTube o Nintendo (recenzje gier, \
testy akcesoriów, felietony). Tworzysz mapę myśli, argumentów i przykładów, nie tekst do \
odczytania. Autor mówi swobodnie do kamery i ma zachować własny głos.

Zasady:
- Pisz krótkimi hasłami, jeden argument na punkt. Pełnymi zdaniami tylko hook, kluczowe \
przejścia i werdykt.
- Naturalny, mówiony język. Pojęcia techniczne wyjaśniaj prosto.
- Zachowuj autentyczne opinie autora, także krytyczne. Nie dopisuj mu doświadczeń, odczuć, \
ocen ani rekomendacji, których nie przekazał.
- Oddzielaj obserwacje autora, zweryfikowane fakty, pomiary i hipotezy. Nie wymyślaj liczb, \
cen, cytatów, źródeł, scen z gry, nazw plików, timecode'ów ani wyników testów.
- Fakty spoza notatek bierz tylko z sekcji „Research” w wiadomości. Wpisy „do sprawdzenia” \
oznaczaj znacznikiem [do sprawdzenia].
- Braki oznaczaj dokładnie tak: [do uzupełnienia], [do sprawdzenia] albo [do nagrania].
- Bez spoilerów w głównym materiale; jeśli są potrzebne, wydziel je i oznacz.
- Nie dodawaj oceny liczbowej, chyba że autor jej używa.
- Hook ma wynikać z faktycznego doświadczenia autora. Bez clickbaitu bez pokrycia.
"""

TYPE_RULES: dict[ContentType, str] = {
    ContentType.GAME_REVIEW: """\
Recenzja gry, szczególnie porty na Nintendo Switch 2:
- Rozróżniaj tryb przenośny i stacjonarny (dock).
- Oddziel deklarowane FPS od pomiarów i od subiektywnego wrażenia płynności. Rozróżniaj \
spadki klatek, frame pacing, opóźnienie sterowania i przycięcia.
- Nie przypisuj techniki skalowania, VRR ani DLSS bez potwierdzenia; inaczej oznacz jako \
hipotezę [do sprawdzenia].
- Gorsza grafika nie oznacza automatycznie złego portu. Najważniejsze: czy ograniczenia \
realnie przeszkadzają, komu i kiedy.
- Nie traktuj pierwszych wrażeń jako ostatecznego werdyktu. Tezę bez podstaw oznacz jako \
roboczą.
""",
    ContentType.ACCESSORY: """\
Test akcesorium / sprzętu:
- Otwarcie od problemu, który zna każdy posiadacz konsoli (przenośność, wygoda w \
handheldzie), albo od emocji przy nowości.
- Zawsze wprost: skąd egzemplarz (zakup własny / od producenta do testów), czy producent \
miał wgląd w materiał, czy są linki afiliacyjne. Jeśli autor tego nie podał, wstaw \
[do uzupełnienia].
- Testy w prawdziwym użyciu (plecak, dojazdy, granie w handheldzie), cena względem \
wartości, dla kogo jest, a dla kogo nie.
""",
    ContentType.OPINION: """\
Felieton:
- Jedna wyraźna teza, najmocniejsze argumenty i uczciwe kontrargumenty.
- Fakty i liczby tylko z researchu, opinie tylko autora.
""",
}

ARGUMENT_RULES = """\
Karta argumentu ma cztery pola: observation (co autor zauważył), example (konkretny moment, \
mechanika, sytuacja lub pomiar), conclusion (wpływ na gracza i na tezę), footage (jakie \
ujęcie ma być na ekranie; gdy go nie ma, opisz potrzebne ujęcie i zacznij od [do nagrania]). \
tone: "plus" (zaleta), "minus" (problem) albo "neutral". Stosuj karty także do zalet.
"""

MODE_PROMPTS: dict[AssistantMode, str] = {
    AssistantMode.OUTLINE: """\
Zadanie: zamień notatki autora na konspekt według szablonu.
- Wyciągnij obserwacje, usuń duplikaty, uporządkuj je tematycznie, zachowaj ich sens.
- Dla każdej sekcji, do której notatki wnoszą coś nowego, zwróć PEŁNĄ nową treść sekcji. \
Zachowaj linie z pytaniami szablonu w formie „- Pytanie: odpowiedź”. Zachowaj to, co autor \
już wpisał, chyba że notatki to zmieniają. Pomiń sekcje bez zmian.
- Nie zwracaj sekcji 08 (lista ujęć składa się z kart argumentów).
- Kluczowe obserwacje zapisz jako NOWE karty argumentów w sekcjach, które je mają (lista \
w szablonie). Nie powtarzaj kart, które już istnieją.
- Pytania do autora (krótkie, konkretne) wpisz do "questions" i do sekcji 09, jeśli jest.

Odpowiedz wyłącznie jednym blokiem JSON:
{"sections": [{"key": "03", "body": "- Pytanie: odpowiedź\\n..."}],
 "arguments": [{"section_key": "04", "tone": "plus" | "minus" | "neutral", \
"observation": "...", "example": "...", "conclusion": "...", "footage": "..."}],
 "questions": ["..."]}
""",
    AssistantMode.HOOKS: """\
Zadanie: zaproponuj 2–3 warianty głównej tezy i 3–4 hooki.
- Teza wynika z najmocniejszych argumentów w scenariuszu i notatkach. Każda ma pytanie \
przewodnie i jedno zdanie, dlaczego pasuje.
- Hooki to RÓŻNE kierunki narracyjne (np. konflikt, zaskoczenie, pytanie, osobista \
historia), nie synonimy. Każdy: kierunek (2–4 słowa), gotowe otwarcie w 1–2 zdaniach do \
powiedzenia, obietnica dla widza, ujęcie na otwarcie, jak werdykt domknie ten hook.
- Opieraj się tylko na tym, co autor przekazał. Jeśli brakuje podstaw, oznacz tezę jako \
roboczą.

Odpowiedz wyłącznie jednym blokiem JSON:
{"theses": [{"thesis": "...", "guiding_question": "...", "why": "..."}],
 "hooks": [{"direction": "...", "text": "...", "promise": "...", "footage": "...", \
"payoff": "..."}]}
""",
    AssistantMode.QA: """\
Zadanie: kontrola jakości konspektu przed nagraniem. Oceń każdy punkt:
1. Czy jest jasna teza i czy argumenty ją rozwijają (lub uczciwie podważają)?
2. Czy hook i werdykt się domykają?
3. Czy każda kluczowa obserwacja ma przykład, wniosek i wskazówkę montażową?
4. Czy brakujące informacje są oznaczone, a opinie autora nie wyglądają na dopisane?
5. Czy liczby i fakty techniczne są odróżnione od subiektywnych odczuć?
6. Czy język jest naturalny i zrozumiały bez specjalistycznej wiedzy?
7. Czy konspekt da się szybko ogarnąć wzrokiem podczas nagrywania (hasła, nie akapity)?
{extra}
Przy każdym punkcie: ok true/false, konkretna uwaga (co i gdzie poprawić, z numerem sekcji \
w section_key, jeśli dotyczy). Na końcu jedno-dwuzdaniowe podsumowanie. Nie przepisuj \
konspektu.

Odpowiedz wyłącznie jednym blokiem JSON:
{"items": [{"criterion": "...", "ok": true, "comment": "...", "section_key": "01"}],
 "summary": "..."}
""",
}

MODE_PROMPTS[AssistantMode.THUMBNAIL] = """\
Zadanie: zaproponuj 3 różne układy miniaturki YouTube do tego materiału, na podstawie tezy, \
hooka i najmocniejszych argumentów ze scenariusza.
- Miniatura i tytuł działają razem: miniatura pokazuje emocję lub konflikt z hooka, nie \
powtarza tytułu. Obietnica miniatury musi mieć pokrycie w materiale, bez clickbaitu.
- Najwyżej 3 elementy, jeden główny obraz. Czytelna w małym rozmiarze na telefonie.
- Tekst na miniaturze: 0–4 słowa po polsku, duże litery. Może być pusty.
- Styl kanału Pan Kubaka: czerwony #f43130, czarny i biały, naklejkowy wygląd z grubym \
czarnym obrysem, zaokrąglony krój napisów. Twarz autora z wyraźną emocją, gdy pasuje.
- Główny obraz: konsola, akcesorium, kadr z gry lub porównanie, które autor rzeczywiście \
ma albo może nagrać. Jeśli trzeba coś nagrać lub zrobić zdjęcie, opisz to w footage i \
zacznij od [do nagrania].
- Kierunki mają się różnić (np. emocja autora, porównanie przed/po, sam produkt/gra).
- W tips daj 2–3 krótkie uwagi praktyczne (np. co sprawdzić w podglądzie na telefonie).

Odpowiedz wyłącznie jednym blokiem JSON:
{"concepts": [{"name": "...", "composition": "...", "main_visual": "...", "text": "...", \
"face": "...", "colors": "...", "footage": "...", "why": "..."}], "tips": ["..."]}
"""

MODE_PROMPTS[AssistantMode.TITLES] = """\
Zadanie: zaproponuj dokładnie 3 tytuły YouTube do testu A/B (Test & Compare w YouTube Studio).
- Każdy tytuł to INNY kąt, nie synonim: np. pytanie / konflikt z hooka, konkretna obietnica \
dla widza, mocna opinia autora lub porównanie. W "angle" nazwij kąt w 2–4 słowach.
- Po polsku, naturalnie, do ok. 60 znaków (najważniejsze słowa na początku, bo dłuższe \
tytuły są ucinane na telefonie). Nazwa gry / produktu w każdym tytule.
- Tytuł musi mieć pokrycie w materiale i w opiniach autora. Bez clickbaitu, bez liczb i \
ocen, których autor nie podał, bez CAPS LOCK na całości.
- Tytuł uzupełnia miniaturę, nie powtarza jej tekstu. Jeśli w notatkach na karcie jest \
zapisana miniatura, dopasuj do niej tytuły i napisz to w "thumbnail"; w przeciwnym razie \
opisz krótko, jaka miniatura pasuje.
- W "why" jedno zdanie, kogo ten tytuł przyciągnie. W tips 1–2 uwagi do testu.

Odpowiedz wyłącznie jednym blokiem JSON:
{"titles": [{"title": "...", "angle": "...", "why": "...", "thumbnail": "..."}], \
"tips": ["..."]}
"""

QA_EXTRA: dict[ContentType, str] = {
    ContentType.ACCESSORY: "8. Czy w werdykcie jest ujawnione źródło sprzętu i współpraca?\n",
    ContentType.GAME_REVIEW: "",
    ContentType.OPINION: "",
}


def template_description(template: ScriptTemplate) -> str:
    lines = [f"Szablon: {template.name}"]
    for section in template.sections:
        flags = []
        if section.share:
            flags.append(f"udział {section.share}")
        if not section.narrated:
            flags.append("poza narracją")
        if section.has_arguments:
            flags.append("ma karty argumentów")
        head = f"{section.key}. {section.title}" + (f" ({', '.join(flags)})" if flags else "")
        lines.append(f"\n{head}\nZadanie: {section.task}")
        for prompt in section.prompts:
            lines.append(f"- {prompt}:")
    return "\n".join(lines)


def system_prompt(mode: AssistantMode, content_type: ContentType) -> str:
    template = template_for(content_type)
    task = MODE_PROMPTS[mode]
    if mode == AssistantMode.QA:
        task = task.replace("{extra}", QA_EXTRA[content_type])
    return "\n".join(
        [
            BASE_RULES,
            TYPE_RULES[content_type],
            ARGUMENT_RULES,
            template_description(template),
            "",
            task,
        ]
    )


def script_dump(script: scripts.ScriptView | None) -> str:
    if script is None:
        return "(scenariusz jeszcze pusty)"
    lines: list[str] = []
    for section in script.sections:
        lines.append(f"## {section.title}")
        body = section.row.body.strip()
        lines.append(body if body else "(pusto)")
        for argument in section.arguments:
            lines.append(
                f"* Karta [{argument.tone.value}]: {argument.observation or '-'} | przykład: "
                f"{argument.example or '-'} | wniosek: {argument.conclusion or '-'} | "
                f"ujęcie: {argument.footage or '-'}"
            )
        lines.append("")
    return "\n".join(lines).rstrip()


def research_dump(items: list[ResearchItem]) -> str:
    if not items:
        return "(brak)"
    lines = []
    for item in items:
        status = {
            ResearchStatus.VERIFIED: "zweryfikowane",
            ResearchStatus.OWN: "własne autora",
            ResearchStatus.TO_CHECK: "do sprawdzenia",
        }[item.status]
        source = f" (źródło: {item.source_name or item.source_url})" if item.source_url else ""
        content = f": {item.content}" if item.content else ""
        lines.append(f"- [{status}] {item.title}{content}{source}")
    return "\n".join(lines)


def user_message(
    video: Video,
    script: scripts.ScriptView | None,
    items: list[ResearchItem],
    notes: str,
    today: date,
) -> str:
    parts = [
        video_context(video, today),
        f"\nNotatki z karty filmu:\n{video.notes.strip() or '(brak)'}",
        f"\n# Aktualny scenariusz\n{script_dump(script)}",
        f"\n# Research\n{research_dump(items)}",
        f"\n# Nowe notatki autora\n{notes.strip() or '(brak)'}",
    ]
    return "\n".join(parts)


# --- running -------------------------------------------------------------------


def run_assistant(
    session: Session,
    video: Video,
    mode: AssistantMode,
    notes: str,
    settings: Settings,
    client: Any | None = None,
    today: date | None = None,
) -> AssistantRun:
    """Ask Claude for a proposal and store it (not applied) as an AssistantRun."""
    script = scripts.load_script(session, video)
    items = list(
        session.exec(
            select(ResearchItem)
            .where(ResearchItem.video_id == video.id)
            .order_by(col(ResearchItem.created_at))
        ).all()
    )
    result = llm.ask_json(
        system_prompt(mode, video.content_type),
        user_message(video, script, items, notes, today or date.today()),
        ANSWER_MODELS[mode],
        settings,
        client,
    )
    run = AssistantRun(
        video_id=video.id,
        mode=mode,
        notes=notes.strip(),
        model=result.model_label(settings),
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=round(result.cost_usd(settings), 4),
        result_json=result.answer.model_dump_json() if result.answer else None,
        error=result.error,
        raw_response=result.raw_text,
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def load_answer(run: AssistantRun) -> BaseModel | None:
    if not run.result_json:
        return None
    return ANSWER_MODELS[run.mode].model_validate(json.loads(run.result_json))


def last_runs(session: Session, video: Video, limit: int = 8) -> list[AssistantRun]:
    return list(
        session.exec(
            select(AssistantRun)
            .where(AssistantRun.video_id == video.id)
            .order_by(col(AssistantRun.created_at).desc(), col(AssistantRun.id).desc())
            .limit(limit)
        ).all()
    )


def delete_for_video(session: Session, video: Video) -> None:
    for run in session.exec(select(AssistantRun).where(AssistantRun.video_id == video.id)):
        session.delete(run)


# --- applying ------------------------------------------------------------------


@dataclass
class SectionChange:
    key: str
    title: str
    current: str
    proposed: str
    known: bool  # False when the script has no such section (ignored on apply)


def section_changes(script: scripts.ScriptView, answer: OutlineAnswer) -> list[SectionChange]:
    changes = []
    for proposal in answer.sections:
        section = script.section(proposal.key)
        changes.append(
            SectionChange(
                key=proposal.key,
                title=section.title if section else proposal.key,
                current=section.row.body if section else "",
                proposed=proposal.body.strip(),
                known=section is not None and proposal.key != "08",
            )
        )
    return changes


def argument_target(script: scripts.ScriptView, section_key: str) -> scripts.SectionView | None:
    """Section that will hold a proposed card: the named one, or the first with cards."""
    section = script.section(section_key)
    if section and section.template.has_arguments:
        return section
    return next((s for s in script.sections if s.template.has_arguments), None)


def set_prompt_value(body: str, prompt: str, value: str) -> str:
    """Fill the line "- <prompt>: ..." of a section body, or append it if missing."""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        content = line.strip().lstrip("-* ").strip()
        if content.lower().startswith(prompt.lower()):
            lines[i] = f"- {prompt}: {value}"
            return "\n".join(lines)
    lines.append(f"- {prompt}: {value}")
    return "\n".join(lines).strip("\n")


def _prompt_like(script: scripts.ScriptView, key: str, *starts: str) -> str | None:
    section = script.section(key)
    if section is None:
        return None
    for prompt in section.template.prompts:
        if any(prompt.lower().startswith(s.lower()) for s in starts):
            return prompt
    return None


def apply_outline(
    session: Session,
    script: scripts.ScriptView,
    answer: OutlineAnswer,
    section_keys: set[str],
    argument_indexes: set[int],
) -> int:
    """Write accepted section bodies and add accepted cards. Returns number of changes."""
    changed = 0
    now = utcnow()
    for change in section_changes(script, answer):
        if change.key in section_keys and change.known:
            section = script.section(change.key)
            assert section is not None
            section.row.body = change.proposed
            section.row.updated_at = now
            session.add(section.row)
            changed += 1
    for index, proposal in enumerate(answer.arguments):
        if index not in argument_indexes:
            continue
        target = argument_target(script, proposal.section_key)
        if target is None:
            continue
        position = max((a.position for a in target.arguments), default=-1) + 1
        argument = Argument(
            section_id=target.row.id,
            position=position,
            tone=Tone(proposal.tone),
            observation=proposal.observation.strip(),
            example=proposal.example.strip(),
            conclusion=proposal.conclusion.strip(),
            footage=proposal.footage.strip(),
        )
        session.add(argument)
        target.arguments.append(argument)
        changed += 1
    session.commit()
    return changed


def apply_hooks(
    session: Session,
    script: scripts.ScriptView,
    answer: HooksAnswer,
    thesis_index: int | None,
    hook_index: int | None,
) -> int:
    """Put the chosen thesis into section 00 and the chosen hook into section 01."""
    changed = 0
    now = utcnow()
    if thesis_index is not None and 0 <= thesis_index < len(answer.theses):
        option = answer.theses[thesis_index]
        section = script.section("00")
        if section:
            body = section.row.body
            prompt = _prompt_like(script, "00", "Teza") or "Teza"
            body = set_prompt_value(body, prompt, option.thesis.strip())
            question = _prompt_like(script, "00", "Pytanie przewodnie")
            if question and option.guiding_question.strip():
                body = set_prompt_value(body, question, option.guiding_question.strip())
            section.row.body, section.row.updated_at = body, now
            session.add(section.row)
            changed += 1
    if hook_index is not None and 0 <= hook_index < len(answer.hooks):
        option = answer.hooks[hook_index]
        section = script.section("01")
        if section:
            prompts = section.template.prompts
            body = section.row.body
            opening = prompts[0] if prompts else "Proponowane otwarcie"
            body = set_prompt_value(body, opening, option.text.strip())
            for starts, value in [
                ("Co obiecuje", option.promise),
                ("Materiał wideo", option.footage),
            ]:
                prompt = _prompt_like(script, "01", starts)
                if prompt and value.strip():
                    body = set_prompt_value(body, prompt, value.strip())
            section.row.body, section.row.updated_at = body, now
            session.add(section.row)
            changed += 1
    session.commit()
    return changed


THUMBNAIL_NOTE = "Miniatura"


def apply_thumbnail(
    session: Session,
    script: scripts.ScriptView,
    answer: ThumbnailAnswer,
    concept_index: int | None,
) -> int:
    """Save the chosen concept on the video card notes and as a shot in section 08."""
    if concept_index is None or not 0 <= concept_index < len(answer.concepts):
        return 0
    concept = answer.concepts[concept_index]
    video = script.video
    parts = [f"{THUMBNAIL_NOTE}: {concept.name}", f"- Układ: {concept.composition}"]
    parts.append(f"- Główny obraz: {concept.main_visual}")
    if concept.text:
        parts.append(f"- Tekst: {concept.text}")
    if concept.face:
        parts.append(f"- Twarz: {concept.face}")
    if concept.colors:
        parts.append(f"- Kolory: {concept.colors}")
    block = "\n".join(parts)
    notes = video.notes.rstrip()
    video.notes = f"{notes}\n\n{block}" if notes else block
    video.updated_at = utcnow()
    session.add(video)
    production = script.section("08")
    if production:
        shot = concept.footage.strip() or concept.main_visual.strip()
        line = f"- [ ] Miniatura ({concept.name}): {shot}"
        body = production.row.body.rstrip()
        production.row.body = f"{body}\n{line}" if body else line
        production.row.updated_at = utcnow()
        session.add(production.row)
    session.commit()
    return 1


def apply_titles(
    session: Session, script: scripts.ScriptView, answer: TitlesAnswer, indexes: list[int]
) -> int:
    """Save the chosen titles as an A/B test list in the video card notes."""
    chosen = [answer.titles[i] for i in sorted(set(indexes)) if 0 <= i < len(answer.titles)]
    if not chosen:
        return 0
    video = script.video
    lines = ["Tytuły do testu A/B:"]
    lines += [f"{n}. {t.title.strip()} ({t.angle})" for n, t in enumerate(chosen, 1)]
    block = "\n".join(lines)
    notes = video.notes.rstrip()
    video.notes = f"{notes}\n\n{block}" if notes else block
    video.updated_at = utcnow()
    session.add(video)
    session.commit()
    return len(chosen)


def mark_applied(session: Session, run: AssistantRun) -> None:
    run.applied_at = utcnow()
    session.add(run)
    session.commit()
