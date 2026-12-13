"""Script operations: create from template, load, markers, shot list, checks, export."""

import re
from dataclasses import dataclass, field

from sqlmodel import Session, col, delete, select

from studio.models import Argument, ContentType, ScriptSection, Stage, Tone, Video, utcnow
from studio.research import service as research
from studio.scripts.templates import (
    SHOTLIST_DEFAULTS,
    TEMPLATES,
    SectionTemplate,
    template_for,
)

MARKER_RE = re.compile(r"\[do (uzupełnienia|sprawdzenia|nagrania)\]", re.IGNORECASE)
MARKER_LABELS = {
    "uzupełnienia": "Do uzupełnienia",
    "sprawdzenia": "Do sprawdzenia",
    "nagrania": "Do nagrania",
}
CHECKBOX_RE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(.+)$")


@dataclass
class SectionView:
    row: ScriptSection
    template: SectionTemplate
    arguments: list[Argument] = field(default_factory=list)

    @property
    def title(self) -> str:
        return f"{self.template.key}. {self.template.title}"


@dataclass
class ScriptView:
    video: Video
    template_name: str
    provisional: bool
    sections: list[SectionView]

    def section(self, key: str) -> SectionView | None:
        return next((s for s in self.sections if s.template.key == key), None)


@dataclass
class Marker:
    kind: str  # uzupełnienia | sprawdzenia | nagrania
    section_title: str
    text: str

    @property
    def label(self) -> str:
        return MARKER_LABELS[self.kind]


@dataclass
class Shot:
    text: str
    done: bool
    source: str  # section title it came from
    from_argument: bool


@dataclass
class Check:
    ok: bool
    label: str


def has_script(session: Session, video: Video) -> bool:
    query = select(ScriptSection.id).where(ScriptSection.video_id == video.id).limit(1)
    return session.exec(query).first() is not None


def create_script(session: Session, video: Video) -> None:
    """Create script sections for a video from its content type template (idempotent)."""
    if has_script(session, video):
        return
    template = template_for(video.content_type)
    for position, section in enumerate(template.sections):
        if section.key == "08":
            body = "\n".join(f"- [ ] {item}" for item in SHOTLIST_DEFAULTS[video.content_type])
        else:
            body = section.initial_body()
        session.add(
            ScriptSection(
                video_id=video.id,
                template_key=template.key,
                key=section.key,
                position=position,
                body=body,
            )
        )
    session.commit()


def delete_script(session: Session, video: Video) -> None:
    section_ids = select(ScriptSection.id).where(ScriptSection.video_id == video.id)
    argument_ids = session.exec(
        select(Argument.id).where(col(Argument.section_id).in_(section_ids))
    ).all()
    research.unpin_arguments(session, list(argument_ids))
    session.exec(delete(Argument).where(col(Argument.section_id).in_(section_ids)))
    session.exec(delete(ScriptSection).where(ScriptSection.video_id == video.id))
    session.commit()


def load_script(session: Session, video: Video) -> ScriptView | None:
    rows = session.exec(
        select(ScriptSection)
        .where(ScriptSection.video_id == video.id)
        .order_by(col(ScriptSection.position))
    ).all()
    if not rows:
        return None
    template = next(t for t in TEMPLATES.values() if t.key == rows[0].template_key)
    args_by_section: dict[int, list[Argument]] = {r.id: [] for r in rows}
    arguments = session.exec(
        select(Argument)
        .where(col(Argument.section_id).in_(list(args_by_section)))
        .order_by(col(Argument.position))
    ).all()
    for argument in arguments:
        args_by_section[argument.section_id].append(argument)
    sections = []
    for row in rows:
        section_template = template.section(row.key) or SectionTemplate(
            key=row.key, title=row.key, task=""
        )
        sections.append(SectionView(row, section_template, args_by_section[row.id]))
    return ScriptView(video, template.name, template.provisional, sections)


# --- editing -----------------------------------------------------------------

ARGUMENT_FIELDS = ("observation", "example", "conclusion", "footage")


def save_form(session: Session, script: ScriptView, form: dict[str, str]) -> None:
    """Apply the whole-script form: section bodies and argument cards."""
    now = utcnow()
    for section in script.sections:
        name = f"section-{section.row.id}"
        if name in form:
            section.row.body = form[name].replace("\r\n", "\n").rstrip()
            section.row.updated_at = now
            session.add(section.row)
        for argument in section.arguments:
            prefix = f"arg-{argument.id}-"
            if prefix + "observation" not in form:
                continue
            for field_name in ARGUMENT_FIELDS:
                setattr(argument, field_name, form.get(prefix + field_name, "").strip())
            argument.tone = Tone(form.get(prefix + "tone", argument.tone))
            argument.footage_done = form.get(prefix + "footage_done") == "on"
            session.add(argument)
    session.commit()


def add_argument(session: Session, script: ScriptView, section_id: int) -> Argument:
    section = next(s for s in script.sections if s.row.id == section_id)
    position = max((a.position for a in section.arguments), default=-1) + 1
    argument = Argument(section_id=section_id, position=position)
    session.add(argument)
    session.commit()
    session.refresh(argument)
    section.arguments.append(argument)
    return argument


def delete_argument(session: Session, script: ScriptView, argument_id: int) -> None:
    for section in script.sections:
        for argument in section.arguments:
            if argument.id == argument_id:
                research.unpin_arguments(session, [argument_id])
                section.arguments.remove(argument)
                session.delete(argument)
                session.commit()
                return


def move_argument(session: Session, script: ScriptView, argument_id: int, delta: int) -> None:
    for section in script.sections:
        ids = [a.id for a in section.arguments]
        if argument_id not in ids:
            continue
        i = ids.index(argument_id)
        j = i + delta
        if 0 <= j < len(ids):
            args = section.arguments
            args[i], args[j] = args[j], args[i]
            for position, argument in enumerate(args):
                argument.position = position
                session.add(argument)
            session.commit()
        return


# --- analysis ----------------------------------------------------------------


def find_markers(text: str, section_title: str) -> list[Marker]:
    markers = []
    for line in text.splitlines():
        for match in MARKER_RE.finditer(line):
            clean = MARKER_RE.sub("", line).strip().lstrip("-* ").strip()
            clean = re.sub(r"\s{2,}", " ", clean).rstrip(":").strip() or "(bez opisu)"
            markers.append(Marker(match.group(1).lower(), section_title, clean))
    return markers


def open_markers(script: ScriptView) -> list[Marker]:
    result: list[Marker] = []
    for section in script.sections:
        result += find_markers(section.row.body, section.title)
        for argument in section.arguments:
            label = argument.observation or "argument"
            for field_name in ARGUMENT_FIELDS:
                for marker in find_markers(getattr(argument, field_name), section.title):
                    if field_name == "footage" and argument.footage_done:
                        continue
                    marker.text = f"{label}: {marker.text}"
                    result.append(marker)
    return result


def shot_list(script: ScriptView) -> list[Shot]:
    """Shots from argument cards plus the checklist lines of section 08."""
    shots: list[Shot] = []
    for section in script.sections:
        for argument in section.arguments:
            if argument.footage.strip():
                text = argument.footage.strip()
                if argument.observation:
                    text = f"{text} (do: {argument.observation})"
                shots.append(Shot(text, argument.footage_done, section.title, True))
    production = script.section("08")
    if production:
        for line in production.row.body.splitlines():
            match = CHECKBOX_RE.match(line)
            if match:
                shots.append(
                    Shot(match.group(2).strip(), match.group(1) != " ", production.title, False)
                )
    return shots


def _filled(body: str) -> bool:
    """True if at least one bullet has content after its prompt, or free text is present."""
    for line in body.splitlines():
        stripped = line.strip().lstrip("-* ").strip()
        if not stripped:
            continue
        if ":" in stripped:
            if stripped.split(":", 1)[1].strip():
                return True
        else:
            return True
    return False


def _disclosure_filled(script: ScriptView) -> bool:
    verdict = script.section("07")
    if verdict is None:
        return False
    for line in verdict.row.body.splitlines():
        content = line.strip().lstrip("-* ")
        if content.lower().startswith("ujawnienie") and ":" in content:
            return bool(content.split(":", 1)[1].strip())
    return False


def checks(script: ScriptView) -> list[Check]:
    result = []
    for key, label in [
        ("00", "Teza zapisana"),
        ("01", "Hook zapisany"),
        ("07", "Werdykt zapisany"),
    ]:
        section = script.section(key)
        if section:
            result.append(Check(_filled(section.row.body), label))
    if script.video.content_type == ContentType.ACCESSORY:
        result.append(Check(_disclosure_filled(script), "Ujawnienie źródła sprzętu w werdykcie"))
    arguments = [a for s in script.sections for a in s.arguments]
    if arguments:
        incomplete = sum(1 for a in arguments if not a.is_complete)
        result.append(
            Check(
                incomplete == 0,
                "Wszystkie argumenty mają 4 pola"
                if incomplete == 0
                else f"Niekompletne argumenty: {incomplete} z {len(arguments)}",
            )
        )
    else:
        result.append(Check(False, "Brak kart argumentów"))
    markers = open_markers(script)
    result.append(
        Check(
            not markers,
            "Brak otwartych znaczników" if not markers else f"Otwarte znaczniki: {len(markers)}",
        )
    )
    shots = shot_list(script)
    missing = sum(1 for s in shots if not s.done)
    result.append(
        Check(
            missing == 0,
            "Wszystkie ujęcia gotowe" if missing == 0 else f"Ujęcia do zrobienia: {missing}",
        )
    )
    return result


# Stages before writing starts; a video in one of them moves to SCRIPT once it has an outline.
EARLY_STAGES = {Stage.IDEA, Stage.RESEARCH}
PRODUCTION_KEYS = {"08", "09"}


def has_content(script: ScriptView) -> bool:
    """True once anything is written in the outline (00–07) or an argument card.

    Production sections 08–09 don't count: 08 starts with a prefilled shot checklist.
    """
    for section in script.sections:
        if section.template.key not in PRODUCTION_KEYS and _filled(section.row.body):
            return True
        for argument in section.arguments:
            if any(getattr(argument, name).strip() for name in ARGUMENT_FIELDS):
                return True
    return False


def promote_to_script_stage(session: Session, script: ScriptView) -> bool:
    """Move an idea/research video to the Scenariusz column when its outline has content.

    Never moves a video backwards from later stages (recording, editing, ...).
    """
    video = script.video
    if video.stage not in EARLY_STAGES or not has_content(script):
        return False
    video.stage = Stage.SCRIPT
    video.updated_at = utcnow()
    session.add(video)
    session.commit()
    return True


# --- export ------------------------------------------------------------------


def to_markdown(script: ScriptView) -> str:
    video = script.video
    lines = [f"# {video.title}", ""]
    if video.subject:
        lines += [f"_{video.content_type.label} · {video.subject}_", ""]
    for section in script.sections:
        lines += [f"## {section.title}", ""]
        if section.row.body.strip():
            lines += [section.row.body.strip(), ""]
        for argument in section.arguments:
            lines += [
                f"- **{argument.tone.label}: {argument.observation or '[do uzupełnienia]'}**",
                f"  - Przykład: {argument.example or '[do uzupełnienia]'}",
                f"  - Wniosek: {argument.conclusion or '[do uzupełnienia]'}",
                f"  - Gdzie to widać: {argument.footage or '[do nagrania]'}"
                + (" ✅" if argument.footage_done else ""),
            ]
        if section.arguments:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def cheat_sheet_lines(body: str) -> list[str]:
    """Filled bullets only (prompts left empty are dropped), for the recording cheat sheet."""
    result = []
    for line in body.splitlines():
        content = line.strip().lstrip("-* ").strip()
        if not content:
            continue
        if ":" in content and not content.split(":", 1)[1].strip():
            continue
        result.append(content)
    return result
