from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session

from studio import tracker
from studio.db import get_session
from studio.models import TYPE_FIELDS, ContentType, Priority, Stage, Video, utcnow

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(
    ContentType=ContentType,
    Stage=Stage,
    Priority=Priority,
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
        request, "video_form.html", {"video": video, "is_new": False, "page": None}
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
    session.delete(_get_video(session, video_id))
    session.commit()
    return RedirectResponse("/board", status_code=303)
