from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from studio import llm, tracker
from studio.config import settings
from studio.db import get_session
from studio.models import (
    TYPE_FIELDS,
    AssistantMode,
    AssistantRun,
    ContentType,
    Priority,
    ResearchItem,
    ResearchKind,
    ResearchStatus,
    Stage,
    Tone,
    Video,
    utcnow,
)
from studio.research import service as research
from studio.research.assistant import SUGGESTIONS
from studio.scripts import assistant
from studio.scripts import service as scripts
from studio.scripts.templates import template_for

HERE = Path(__file__).parent


def cost_label(run) -> str:
    """'w abonamencie' for Claude Code runs, otherwise the API cost estimate."""
    if run.model.startswith(llm.SUBSCRIPTION_PREFIX):
        return "w abonamencie"
    return f"koszt około ${run.cost_usd:.3f}"


def backend_label() -> str:
    if llm.resolve_backend(settings) == "claude_code":
        return f"abonament Claude przez Claude Code, model {settings.model}"
    return f"Claude API (płatne za tokeny), model {settings.model}"


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(
    ContentType=ContentType,
    Stage=Stage,
    Priority=Priority,
    Tone=Tone,
    AssistantMode=AssistantMode,
    ResearchKind=ResearchKind,
    ResearchStatus=ResearchStatus,
    cheat_sheet_lines=scripts.cheat_sheet_lines,
    cost_label=cost_label,
    backend_label=backend_label,
    TYPE_FIELDS=TYPE_FIELDS,
    today=date.today,
)

app = FastAPI(title="Studio")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

SessionDep = Annotated[Session, Depends(get_session)]

DATE_FIELDS = {"planned_publish_date", "published_date", "release_date"}
TEXT_FIELDS = {
    "youtube_video_id", "game_title", "platform", "manufacturer", "product_model", "topic",
}  # fmt: skip


def parse_type(value: str | None) -> ContentType | None:
    try:
        return ContentType(value) if value else None
    except ValueError:
        return None


def _get_video(session: Session, video_id: int) -> Video:
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "Nie ma takiego filmu")
    return video


def apply_form(video: Video, form: dict[str, str]) -> Video:
    """Copy submitted form values onto a video. Empty strings become None."""
    title = form.get("title", "").strip()
    if not title:
        raise HTTPException(422, "Tytuł jest wymagany")
    video.title = title
    video.content_type = ContentType(form.get("content_type", video.content_type))
    video.stage = Stage(form.get("stage", video.stage))
    video.priority = Priority(form.get("priority", video.priority))
    video.notes = form.get("notes", "").strip()
    for name in DATE_FIELDS:
        if name in form:
            raw = form[name].strip()
            setattr(video, name, date.fromisoformat(raw) if raw else None)
    for name in TEXT_FIELDS:
        if name in form:
            setattr(video, name, form[name].strip() or None)
    video.updated_at = utcnow()
    return video


@app.get("/")
def index() -> RedirectResponse:
    return RedirectResponse("/board", status_code=303)


@app.get("/board", response_class=HTMLResponse)
def board_view(request: Request, session: SessionDep, type: str | None = None):
    content_type = parse_type(type)
    return templates.TemplateResponse(
        request,
        "board.html",
        {
            "columns": tracker.board(session, content_type),
            "active_type": content_type,
            "page": "board",
        },
    )


@app.get("/backlog", response_class=HTMLResponse)
def backlog_view(request: Request, session: SessionDep, type: str | None = None):
    content_type = parse_type(type)
    return templates.TemplateResponse(
        request,
        "backlog.html",
        {
            "videos": tracker.backlog(session, content_type),
            "active_type": content_type,
            "page": "backlog",
        },
    )


@app.get("/calendar", response_class=HTMLResponse)
def calendar_view(
    request: Request,
    session: SessionDep,
    year: int | None = None,
    month: int | None = None,
    type: str | None = None,
):
    today = date.today()
    year = year or today.year
    month = month if month and 1 <= month <= 12 else today.month
    content_type = parse_type(type)
    weeks = tracker.month_weeks(year, month)
    by_day = tracker.videos_by_day(session, weeks[0][0], weeks[-1][-1], content_type)
    unscheduled = [
        v
        for stage, videos in tracker.board(session, content_type).items()
        if stage not in (Stage.IDEA, Stage.PUBLISHED)
        for v in videos
        if v.planned_publish_date is None
    ]
    return templates.TemplateResponse(
        request,
        "calendar.html",
        {
            "year": year,
            "month": month,
            "month_name": tracker.MONTH_NAMES[month - 1],
            "weekday_names": tracker.WEEKDAY_NAMES,
            "weeks": weeks,
            "by_day": by_day,
            "prev": tracker.shift_month(year, month, -1),
            "next": tracker.shift_month(year, month, 1),
            "unscheduled": unscheduled,
            "active_type": content_type,
            "page": "calendar",
        },
    )


@app.get("/videos/new", response_class=HTMLResponse)
def new_video(request: Request, type: str | None = None, stage: str | None = None):
    video = Video(
        title="",
        content_type=parse_type(type) or ContentType.GAME_REVIEW,
        stage=Stage(stage) if stage in Stage._value2member_map_ else Stage.IDEA,
    )
    return templates.TemplateResponse(
        request, "video_form.html", {"video": video, "is_new": True, "page": None}
    )


@app.post("/videos")
async def create_video(request: Request, session: SessionDep):
    form = {k: str(v) for k, v in (await request.form()).items()}
    video = apply_form(Video(title=""), form)
    session.add(video)
    session.commit()
    session.refresh(video)
    return RedirectResponse(f"/videos/{video.id}", status_code=303)


@app.get("/videos/{video_id}", response_class=HTMLResponse)
def video_detail(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    return templates.TemplateResponse(
        request,
        "video_form.html",
        {"video": video, "is_new": False, "page": None, "tab": "card"},
    )


@app.post("/videos/{video_id}")
async def update_video(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    form = {k: str(v) for k, v in (await request.form()).items()}
    previous_stage = video.stage
    apply_form(video, form)
    if video.stage != previous_stage:
        tracker.move_to_stage(session, video, video.stage)
    else:
        session.add(video)
        session.commit()
    return RedirectResponse(f"/videos/{video.id}?saved=1", status_code=303)


@app.post("/videos/{video_id}/stage")
async def change_stage(request: Request, session: SessionDep, video_id: int):
    """Used by board drag & drop (fetch, returns 204) and by plain forms (redirect back)."""
    video = _get_video(session, video_id)
    form = await request.form()
    try:
        stage = Stage(str(form.get("stage", "")))
    except ValueError as exc:
        raise HTTPException(422, "Nieznany etap") from exc
    tracker.move_to_stage(session, video, stage)
    if request.headers.get("x-requested-with") == "fetch":
        return Response(status_code=204)
    return RedirectResponse(str(form.get("next") or "/board"), status_code=303)


@app.post("/videos/{video_id}/delete")
def delete_video(session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    scripts.delete_script(session, video)
    research.delete_for_video(session, video)
    assistant.delete_for_video(session, video)
    session.delete(video)
    session.commit()
    return RedirectResponse("/board", status_code=303)


# --- scripts -----------------------------------------------------------------


@app.get("/videos/{video_id}/script", response_class=HTMLResponse)
def script_view(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    script = scripts.load_script(session, video)
    context = {"video": video, "script": script, "page": None, "tab": "script"}
    if script is None:
        context["template"] = template_for(video.content_type)
    else:
        context |= {
            "markers": scripts.open_markers(script),
            "shots": scripts.shot_list(script),
            "checks": scripts.checks(script),
            "research_by_arg": research.items_by_argument(session, video),
        }
    return templates.TemplateResponse(request, "script.html", context)


@app.post("/videos/{video_id}/script/create")
def script_create(session: SessionDep, video_id: int):
    scripts.create_script(session, _get_video(session, video_id))
    return RedirectResponse(f"/videos/{video_id}/script", status_code=303)


@app.post("/videos/{video_id}/script/delete")
def script_delete(session: SessionDep, video_id: int):
    scripts.delete_script(session, _get_video(session, video_id))
    return RedirectResponse(f"/videos/{video_id}/script", status_code=303)


@app.post("/videos/{video_id}/script")
async def script_save(request: Request, session: SessionDep, video_id: int):
    """Save the whole outline, then run the optional action of the button that was pressed."""
    video = _get_video(session, video_id)
    script = scripts.load_script(session, video)
    if script is None:
        raise HTTPException(404, "Ten film nie ma jeszcze scenariusza")
    form = {k: str(v) for k, v in (await request.form()).items()}
    scripts.save_form(session, script, form)

    action, _, raw_id = form.get("action", "save").partition(":")
    anchor = ""
    try:
        target = int(raw_id) if raw_id else None
    except ValueError:
        target = None
    if action == "add_arg" and target is not None:
        argument = scripts.add_argument(session, script, target)
        anchor = f"#arg-{argument.id}"
    elif action == "del_arg" and target is not None:
        scripts.delete_argument(session, script, target)
    elif action in ("up", "down") and target is not None:
        scripts.move_argument(session, script, target, -1 if action == "up" else 1)
        anchor = f"#arg-{target}"
    elif form.get("anchor", "").startswith("#"):
        anchor = form["anchor"]
    scripts.promote_to_script_stage(session, script)
    saved = "?saved=1" if action == "save" else ""
    return RedirectResponse(f"/videos/{video_id}/script{saved}{anchor}", status_code=303)


@app.get("/videos/{video_id}/script/sheet", response_class=HTMLResponse)
def script_sheet(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    script = scripts.load_script(session, video)
    if script is None:
        return RedirectResponse(f"/videos/{video_id}/script", status_code=303)
    return templates.TemplateResponse(
        request,
        "sheet.html",
        {
            "video": video,
            "script": script,
            "shots": scripts.shot_list(script),
            "research_by_arg": research.items_by_argument(session, video),
            "page": None,
            "tab": "sheet",
        },
    )


@app.get("/videos/{video_id}/script.md")
def script_markdown(session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    script = scripts.load_script(session, video)
    if script is None:
        raise HTTPException(404, "Ten film nie ma jeszcze scenariusza")
    return PlainTextResponse(
        scripts.to_markdown(script),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="scenariusz-{video_id}.md"'},
    )


# --- research ----------------------------------------------------------------


def _get_item(session: Session, video: Video, item_id: int) -> ResearchItem:
    item = session.get(ResearchItem, item_id)
    if item is None or item.video_id != video.id:
        raise HTTPException(404, "Nie ma takiego wpisu")
    return item


@app.get("/videos/{video_id}/research", response_class=HTMLResponse)
def research_view(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    items = research.items_for_video(session, video)
    runs = research.last_runs(session, video)
    run_id = request.query_params.get("run")
    current_run = next((r for r in runs if str(r.id) == run_id), None)
    return templates.TemplateResponse(
        request,
        "research.html",
        {
            "video": video,
            "items": items,
            "open_count": sum(1 for i in items if i.status == ResearchStatus.TO_CHECK),
            "arguments": research.argument_choices(session, video),
            "suggestions": SUGGESTIONS[video.content_type],
            "runs": runs,
            "current_run": current_run,
            "max_searches": settings.research_max_searches,
            "page": None,
            "tab": "research",
        },
    )


@app.post("/videos/{video_id}/research")
async def research_add(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not form.get("title", "").strip():
        raise HTTPException(422, "Tytuł wpisu jest wymagany")
    item = research.apply_form(ResearchItem(video_id=video.id, title=""), form)
    session.add(item)
    session.commit()
    return RedirectResponse(f"/videos/{video_id}/research#item-{item.id}", status_code=303)


@app.post("/videos/{video_id}/research/ask")
async def research_ask(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    form = await request.form()
    question = str(form.get("question", "")).strip()
    if not question:
        raise HTTPException(422, "Wpisz, czego szukasz")
    run, _ = research.ask_assistant(session, video, question, settings)
    return RedirectResponse(f"/videos/{video_id}/research?run={run.id}", status_code=303)


@app.post("/videos/{video_id}/research/{item_id}")
async def research_update(request: Request, session: SessionDep, video_id: int, item_id: int):
    video = _get_video(session, video_id)
    item = _get_item(session, video, item_id)
    form = {k: str(v) for k, v in (await request.form()).items()}
    if "pin_only" not in form:
        research.apply_form(item, form)
    raw_arg = form.get("argument_id", "")
    research.set_pin(session, item, int(raw_arg) if raw_arg.isdigit() else None, video)
    back = form.get("next") or f"/videos/{video_id}/research#item-{item.id}"
    return RedirectResponse(back, status_code=303)


@app.post("/videos/{video_id}/research/{item_id}/delete")
def research_delete(session: SessionDep, video_id: int, item_id: int):
    video = _get_video(session, video_id)
    session.delete(_get_item(session, video, item_id))
    session.commit()
    return RedirectResponse(f"/videos/{video_id}/research", status_code=303)


# --- script assistant ----------------------------------------------------------


def _get_run(session: Session, video: Video, run_id: int) -> AssistantRun:
    run = session.get(AssistantRun, run_id)
    if run is None or run.video_id != video.id:
        raise HTTPException(404, "Nie ma takiej propozycji")
    return run


@app.get("/videos/{video_id}/assistant", response_class=HTMLResponse)
def assistant_view(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    script = scripts.load_script(session, video)
    return templates.TemplateResponse(
        request,
        "assistant.html",
        {
            "video": video,
            "script": script,
            "runs": assistant.last_runs(session, video),
            "script_ready": script is not None and scripts.has_content(script),
            "page": None,
            "tab": "assistant",
        },
    )


@app.post("/videos/{video_id}/assistant")
async def assistant_run(request: Request, session: SessionDep, video_id: int):
    video = _get_video(session, video_id)
    form = await request.form()
    try:
        mode = AssistantMode(str(form.get("mode", "")))
    except ValueError as exc:
        raise HTTPException(422, "Nieznany tryb asystenta") from exc
    notes = str(form.get("notes", "")).strip()
    if mode in (AssistantMode.THUMBNAIL, AssistantMode.TITLES):
        script = scripts.load_script(session, video)
        if script is None or not scripts.has_content(script):
            raise HTTPException(422, "Najpierw uzupełnij scenariusz: tezę, hook albo argumenty")
    if mode == AssistantMode.OUTLINE and not notes:
        raise HTTPException(422, "Wklej notatki, z których mam ułożyć konspekt")
    scripts.create_script(session, video)  # proposals need sections to land in
    run = assistant.run_assistant(session, video, mode, notes, settings)
    return RedirectResponse(f"/videos/{video_id}/assistant/{run.id}", status_code=303)


@app.get("/videos/{video_id}/assistant/{run_id}", response_class=HTMLResponse)
def assistant_proposal(request: Request, session: SessionDep, video_id: int, run_id: int):
    video = _get_video(session, video_id)
    run = _get_run(session, video, run_id)
    script = scripts.load_script(session, video)
    answer = assistant.load_answer(run)
    context = {
        "video": video,
        "run": run,
        "answer": answer,
        "script": script,
        "page": None,
        "tab": "assistant",
    }
    if run.mode == AssistantMode.OUTLINE and answer is not None and script is not None:
        context["changes"] = assistant.section_changes(script, answer)
        context["targets"] = [
            assistant.argument_target(script, a.section_key) for a in answer.arguments
        ]
    return templates.TemplateResponse(request, "assistant_proposal.html", context)


def _int_or_none(value: object) -> int | None:
    text = str(value or "")
    return int(text) if text.isdigit() else None


@app.post("/videos/{video_id}/assistant/{run_id}/apply")
async def assistant_apply(request: Request, session: SessionDep, video_id: int, run_id: int):
    video = _get_video(session, video_id)
    run = _get_run(session, video, run_id)
    script = scripts.load_script(session, video)
    answer = assistant.load_answer(run)
    if script is None or answer is None or run.mode == AssistantMode.QA:
        raise HTTPException(422, "Tej propozycji nie da się zastosować")
    form = await request.form()
    if isinstance(answer, assistant.OutlineAnswer):
        assistant.apply_outline(
            session,
            script,
            answer,
            {str(k) for k in form.getlist("section")},
            {int(i) for i in form.getlist("argument") if str(i).isdigit()},
        )
    elif isinstance(answer, assistant.TitlesAnswer):
        indexes = [int(i) for i in form.getlist("title") if str(i).isdigit()]
        assistant.apply_titles(session, script, answer, indexes)
    elif isinstance(answer, assistant.ThumbnailAnswer):
        assistant.apply_thumbnail(session, script, answer, _int_or_none(form.get("concept")))
    elif isinstance(answer, assistant.HooksAnswer):
        assistant.apply_hooks(
            session,
            script,
            answer,
            _int_or_none(form.get("thesis")),
            _int_or_none(form.get("hook")),
        )
    assistant.mark_applied(session, run)
    reloaded = scripts.load_script(session, video)
    if reloaded is not None:
        scripts.promote_to_script_stage(session, reloaded)
    return RedirectResponse(f"/videos/{video_id}/script?saved=1", status_code=303)
