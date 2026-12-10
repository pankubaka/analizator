"""'Twoje 5 reguł': the LLM turns aggregated stats into a few rules, cached by the stats they came from."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from vra.analysis import llm
from vra.patterns.aggregate import MIN_VIDEOS, PatternStats, stats_text


class Rule(BaseModel):
    rule: str = Field(description="Reguła w trybie rozkazującym, jedno krótkie zdanie.")
    why: str = Field(description="Dowód z liczb: które tagi/grupy, ile materiałów, jaka strata.")
    applies_to: str = Field(description="Gdzie stosować: np. 'rolki', 'długie filmy YT', 'wszystko'.")
    confidence: Literal["low", "medium", "high"]


class PatternRules(BaseModel):
    headline: str = Field(description="Jedno zdanie: najważniejszy wzorzec u tego twórcy.")
    rules: list[Rule] = Field(description="Od 1 do 5 reguł, najważniejsza pierwsza.")
    caveats: list[str] = Field(description="Ograniczenia danych, max 3 krótkie punkty.")


SYSTEM = """\
Jesteś analitykiem retencji wideo. Dostajesz zagregowane statystyki z analiz wielu materiałów \
jednego twórcy (YouTube, rolki IG/FB/TikTok): tagi przypisane spadkom i momentom, w których \
widzowie zostają, typy hooków, tempo montażu, wyniki według platform. Piszesz po polsku, krótko \
i konkretnie, do twórcy, który montuje sam."""

TASK = """\
Na podstawie statystyk poniżej sformułuj maksymalnie 5 reguł „co robić / czego unikać” dla \
kolejnych materiałów.
- Każda reguła musi wynikać z liczb: wskaż tag albo grupę, w ilu materiałach to wystąpiło i jaką \
stratę lub zysk widać. Nie wymyślaj wzorców, których dane nie pokazują.
- Wzorzec z jednego materiału to anegdota: daj mu confidence low albo go pomiń.
- Porównuj spadki z momentami trzymania: tag częsty w spadkach, ale równie częsty w trzymaniu, \
nie jest przyczyną.
- Materiały mają różne style (np. gadająca głowa, gameplay, inspiracyjna rolka na muzyce z \
trendu). Nie przenoś wzorców jednego stylu na inny: w applies_to podaj styl, a regułę dla \
wszystkich stylów dawaj tylko wtedy, gdy wzorzec widać w kilku stylach.
- Długie filmy i rolki mają inne hooki i inną skalę strat: nie mieszaj ich w jednej regule, \
chyba że wzorzec wyraźnie widać w obu.
- Jeśli są hity ([HIT]), szukaj przede wszystkim tego, co odróżnia je od reszty (hook, tempo, \
pominięcia, udostępnienia). Retencja to nie wszystko: materiał z gorszą krzywą, ale z dużą \
liczbą udostępnień, też uczy, co działa.
- Naturalny odpływ i czynniki zewnętrzne to nie reguły do poprawy.
- Pisz polskimi nazwami zjawisk, bez angielskich nazw tagów w nawiasach.
- {sample_note}

Statystyki:
{stats}"""


class RulesRecord(BaseModel):
    key: str
    model: str
    created_at: str
    rules: PatternRules | None = None
    raw: str | None = None
    warning: str | None = None
    usage: llm.Usage


def stats_key(text: str, model: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()[:16]


def build_prompt(stats: PatternStats) -> str:
    n = len(stats.videos)
    note = (
        f"Materiałów jest tylko {n} (wiarygodne wzorce od ok. {MIN_VIDEOS}): podaj najwyżej 3 reguły, "
        "wszystkie z confidence low, i powiedz w caveats, ile materiałów jeszcze potrzeba."
        if n < MIN_VIDEOS
        else f"Materiałów: {n}."
    )
    return TASK.format(sample_note=note, stats=stats_text(stats))


def load(path: Path) -> RulesRecord | None:
    try:
        return RulesRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def generate(
    client: Any, stats: PatternStats, *, model: str, cache: Path, effort: str = "medium", force: bool = False
) -> tuple[RulesRecord, bool]:
    """(record, from_cache). Calls the model only when the stats changed since the last run."""
    prompt = build_prompt(stats)
    key = stats_key(prompt, model)
    cached = load(cache)
    if cached and cached.key == key and cached.rules is not None and not force:
        return cached, True
    res = llm.call_structured(
        client,
        model=model,
        system=SYSTEM,
        content=[{"type": "text", "text": prompt}],
        schema=PatternRules,
        effort=effort,
    )
    record = RulesRecord(
        key=key,
        model=res.model,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        rules=res.parsed,
        raw=None if res.parsed else res.raw,
        warning=res.warning,
        usage=res.usage,
    )
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    return record, False
