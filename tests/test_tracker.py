from datetime import date

from studio import tracker
from studio.models import ContentType, Priority, Stage, Video


def add(session, **kw):
    video = Video(title=kw.pop("title", "x"), **kw)
    session.add(video)
    session.commit()
    session.refresh(video)
    return video


def test_board_groups_by_stage_and_sorts_dated_first(session):
    add(session, title="no date", stage=Stage.SCRIPT, priority=Priority.HIGH)
    add(session, title="later", stage=Stage.SCRIPT, planned_publish_date=date(2027, 1, 10))
    add(session, title="sooner", stage=Stage.SCRIPT, planned_publish_date=date(2027, 1, 3))
    add(session, title="idea", stage=Stage.IDEA)

    columns = tracker.board(session)

    assert list(columns) == list(Stage)
    assert [v.title for v in columns[Stage.SCRIPT]] == ["sooner", "later", "no date"]
    assert [v.title for v in columns[Stage.IDEA]] == ["idea"]


def test_board_filters_by_content_type(session):
    add(session, title="game", content_type=ContentType.GAME_REVIEW)
    add(session, title="pad", content_type=ContentType.ACCESSORY)

    columns = tracker.board(session, ContentType.ACCESSORY)

    assert [v.title for v in columns[Stage.IDEA]] == ["pad"]


def test_backlog_only_ideas_by_priority(session):
    add(session, title="low", priority=Priority.LOW)
    add(session, title="high", priority=Priority.HIGH)
    add(session, title="medium", priority=Priority.MEDIUM)
    add(session, title="started", stage=Stage.RESEARCH, priority=Priority.HIGH)

    assert [v.title for v in tracker.backlog(session)] == ["high", "medium", "low"]


def test_move_to_published_sets_published_date_once(session):
    video = add(session, stage=Stage.SCHEDULED)
    tracker.move_to_stage(session, video, Stage.PUBLISHED, today=date(2026, 12, 13))
    assert video.published_date == date(2026, 12, 13)

    tracker.move_to_stage(session, video, Stage.EDITING)
    tracker.move_to_stage(session, video, Stage.PUBLISHED, today=date(2027, 1, 1))
    assert video.published_date == date(2026, 12, 13)


def test_month_weeks_start_monday_and_cover_month():
    weeks = tracker.month_weeks(2026, 12)
    assert weeks[0][0] == date(2026, 11, 30)  # Monday
    assert all(len(w) == 7 for w in weeks)
    assert weeks[-1][-1] >= date(2026, 12, 31)


def test_shift_month_wraps_years():
    assert tracker.shift_month(2026, 12, 1) == (2027, 1)
    assert tracker.shift_month(2026, 1, -1) == (2025, 12)


def test_videos_by_day_uses_published_date_for_published(session):
    add(session, title="planned", planned_publish_date=date(2026, 12, 20))
    add(
        session,
        title="out",
        stage=Stage.PUBLISHED,
        planned_publish_date=date(2026, 12, 1),
        published_date=date(2026, 12, 5),
    )
    add(session, title="far", planned_publish_date=date(2027, 3, 1))

    by_day = tracker.videos_by_day(session, date(2026, 12, 1), date(2026, 12, 31))

    assert [v.title for v in by_day[date(2026, 12, 20)]] == ["planned"]
    assert [v.title for v in by_day[date(2026, 12, 5)]] == ["out"]
    assert date(2026, 12, 1) not in by_day
