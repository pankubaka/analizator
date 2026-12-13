from studio.models import ContentType, Stage, Video


def test_pages_render(client):
    for path in ["/board", "/backlog", "/calendar", "/videos/new", "/board?type=accessory"]:
        r = client.get(path)
        assert r.status_code == 200, path


def test_create_accessory_video_and_edit(client, session):
    r = client.post(
        "/videos",
        data={
            "title": "Test pada X",
            "content_type": "accessory",
            "stage": "idea",
            "priority": "high",
            "manufacturer": "8BitDo",
            "product_model": "Ultimate 2",
            "planned_publish_date": "2026-12-20",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    video_id = int(r.headers["location"].rsplit("/", 1)[1])

    video = session.get(Video, video_id)
    assert video.content_type == ContentType.ACCESSORY
    assert video.subject == "8BitDo · Ultimate 2"
    assert video.game_title is None

    page = client.get(f"/videos/{video_id}")
    assert "Ultimate 2" in page.text

    board = client.get("/board?type=accessory")
    assert "Test pada X" in board.text
    assert "Test pada X" not in client.get("/board?type=game_review").text

    cal = client.get("/calendar?year=2026&month=12")
    assert "Test pada X" in cal.text


def test_stage_change_via_fetch_and_form(client, session):
    video = Video(title="Recenzja", stage=Stage.IDEA)
    session.add(video)
    session.commit()

    r = client.post(
        f"/videos/{video.id}/stage", data={"stage": "script"}, headers={"X-Requested-With": "fetch"}
    )
    assert r.status_code == 204
    session.refresh(video)
    assert video.stage == Stage.SCRIPT

    r = client.post(
        f"/videos/{video.id}/stage",
        data={"stage": "published", "next": "/backlog"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/backlog"
    session.refresh(video)
    assert video.published_date is not None


def test_missing_title_rejected(client):
    r = client.post("/videos", data={"title": "  ", "content_type": "opinion"})
    assert r.status_code == 422


def test_delete(client, session):
    video = Video(title="Do usunięcia")
    session.add(video)
    session.commit()
    video_id = video.id
    client.post(f"/videos/{video_id}/delete")
    session.expire_all()
    assert session.get(Video, video_id) is None
