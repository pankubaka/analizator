"""Tracker queries and pure helpers (board, backlog, calendar)."""

import calendar
from collections import defaultdict
from datetime import date

from sqlmodel import Session, select

from studio.models import ContentType, Stage, Video, utcnow

MONTH_NAMES = [
    "Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec",
    "Lipiec", "Sierpień", "Wrzesień", "Październik", "Listopad", "Grudzień",
]  # fmt: skip
WEEKDAY_NAMES = ["Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Nd"]


def _filtered(content_type: ContentType | None):
    query = select(Video)
    if content_type is not None:
        query = query.where(Video.content_type == content_type)
    return query


def board(session: Session, content_type: ContentType | None = None) -> dict[Stage, list[Video]]:
    """Videos grouped by stage, in stage order. Within a stage: dated first, then by priority."""
    columns: dict[Stage, list[Video]] = {stage: [] for stage in Stage}
    for video in session.exec(_filtered(content_type)).all():
        columns[video.stage].append(video)
    for videos in columns.values():
        videos.sort(key=board_sort_key)
    return columns


def board_sort_key(video: Video) -> tuple:
    return (
        video.planned_publish_date is None,
        video.planned_publish_date or date.max,
        video.priority.rank,
        video.created_at,
    )


def backlog(session: Session, content_type: ContentType | None = None) -> list[Video]:
    """Ideas not yet started, most important first."""
    query = _filtered(content_type).where(Video.stage == Stage.IDEA)
    videos = list(session.exec(query).all())
    videos.sort(key=lambda v: (v.priority.rank, v.created_at))
    return videos


def move_to_stage(session: Session, video: Video, stage: Stage, today: date | None = None) -> Video:
    video.stage = stage
    if stage == Stage.PUBLISHED and video.published_date is None:
        video.published_date = today or date.today()
    video.updated_at = utcnow()
    session.add(video)
    session.commit()
    session.refresh(video)
    return video


def month_weeks(year: int, month: int) -> list[list[date]]:
    """Calendar weeks (Monday first) covering the month, including edge days of nearby months."""
    return calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def videos_by_day(
    session: Session, start: date, end: date, content_type: ContentType | None = None
) -> dict[date, list[Video]]:
    """Videos whose planned (or actual, if published) date falls in [start, end]."""
    result: dict[date, list[Video]] = defaultdict(list)
    for video in session.exec(_filtered(content_type)).all():
        day = calendar_date(video)
        if day is not None and start <= day <= end:
            result[day].append(video)
    return result


def calendar_date(video: Video) -> date | None:
    if video.stage == Stage.PUBLISHED and video.published_date:
        return video.published_date
    return video.planned_publish_date
