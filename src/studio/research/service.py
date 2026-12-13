"""Research items: create, edit, pin to argument cards, and store assistant results."""

from collections import defaultdict
from datetime import date

from sqlmodel import Session, col, delete, select

from studio.config import Settings
from studio.models import (
    Argument,
    ResearchItem,
    ResearchKind,
    ResearchRun,
    ResearchStatus,
    ScriptSection,
    Video,
)
from studio.research.assistant import AssistantResult, run_research


def items_for_video(session: Session, video: Video) -> list[ResearchItem]:
    return list(
        session.exec(
            select(ResearchItem)
            .where(ResearchItem.video_id == video.id)
            .order_by(col(ResearchItem.created_at).desc())
        ).all()
    )


def items_by_argument(session: Session, video: Video) -> dict[int, list[ResearchItem]]:
    result: dict[int, list[ResearchItem]] = defaultdict(list)
    for item in items_for_video(session, video):
        if item.argument_id is not None:
            result[item.argument_id].append(item)
    return result


def argument_choices(session: Session, video: Video) -> list[tuple[int, str]]:
    """(argument id, label) for every argument card of the video's script, in script order."""
    rows = session.exec(
        select(Argument, ScriptSection)
        .join(ScriptSection, col(Argument.section_id) == col(ScriptSection.id))
        .where(ScriptSection.video_id == video.id)
        .order_by(col(ScriptSection.position), col(Argument.position))
    ).all()
    choices = []
    for argument, section in rows:
        label = argument.observation.strip() or "(argument bez obserwacji)"
        choices.append((argument.id, f"{section.key}. {label[:70]}"))
    return choices


def apply_form(item: ResearchItem, form: dict[str, str]) -> ResearchItem:
    item.title = form.get("title", item.title).strip() or item.title
    item.content = form.get("content", item.content).strip()
    item.kind = ResearchKind(form.get("kind", item.kind))
    item.status = ResearchStatus(form.get("status", item.status))
    item.source_url = form.get("source_url", item.source_url or "").strip() or None
    item.source_name = form.get("source_name", item.source_name or "").strip() or None
    raw_date = form.get("checked_on", "").strip()
    item.checked_on = date.fromisoformat(raw_date) if raw_date else None
    if item.status == ResearchStatus.VERIFIED and item.checked_on is None:
        item.checked_on = date.today()
    return item


def set_pin(session: Session, item: ResearchItem, argument_id: int | None, video: Video) -> None:
    valid = {a for a, _ in argument_choices(session, video)}
    item.argument_id = argument_id if argument_id in valid else None
    session.add(item)
    session.commit()


def unpin_arguments(session: Session, argument_ids: list[int]) -> None:
    """Called before argument cards are deleted, so research stays on the video."""
    for item in session.exec(
        select(ResearchItem).where(col(ResearchItem.argument_id).in_(argument_ids))
    ).all():
        item.argument_id = None
        session.add(item)
    session.commit()


def delete_for_video(session: Session, video: Video) -> None:
    session.exec(delete(ResearchItem).where(ResearchItem.video_id == video.id))
    session.exec(delete(ResearchRun).where(ResearchRun.video_id == video.id))
    session.commit()


def last_runs(session: Session, video: Video, limit: int = 5) -> list[ResearchRun]:
    return list(
        session.exec(
            select(ResearchRun)
            .where(ResearchRun.video_id == video.id)
            .order_by(col(ResearchRun.created_at).desc())
            .limit(limit)
        ).all()
    )


def ask_assistant(
    session: Session,
    video: Video,
    question: str,
    settings: Settings,
    client=None,
) -> tuple[ResearchRun, AssistantResult]:
    """Run the assistant, store found facts as 'to check' items and log the run."""
    result = run_research(question, video, settings, client=client)
    added = 0
    if result.answer:
        for fact in result.answer.facts:
            session.add(
                ResearchItem(
                    video_id=video.id,
                    kind=ResearchKind(fact.kind),
                    status=ResearchStatus.TO_CHECK,
                    title=fact.title.strip()[:200],
                    content=fact.content.strip(),
                    source_url=fact.source_url,
                    source_name=fact.source_name,
                    checked_on=date.today(),
                    from_assistant=True,
                )
            )
            added += 1
    run = ResearchRun(
        video_id=video.id,
        question=question,
        model=result.model_label(settings),
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        web_searches=result.web_searches,
        cost_usd=round(result.cost_usd(settings), 4),
        items_added=added,
        error=result.error,
        raw_response=result.raw_text,
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    return run, result
