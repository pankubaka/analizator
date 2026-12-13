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


def test_script_flow(client, session):
    video = Video(title="Recenzja Metroid", content_type=ContentType.GAME_REVIEW)
    session.add(video)
    session.commit()
    vid = video.id

    page = client.get(f"/videos/{vid}/script")
    assert "Utwórz scenariusz" in page.text

    client.post(f"/videos/{vid}/script/create")
    page = client.get(f"/videos/{vid}/script")
    assert "03. Doświadczenie z rozgrywki" in page.text
    assert "Ten film nie ma jeszcze scenariusza" not in page.text

    import re

    section_04 = re.search(r'id="sec-04".*?name="section-(\d+)"', page.text, re.S).group(1)
    r = client.post(
        f"/videos/{vid}/script",
        data={"action": f"add_arg:{section_04}"},
        follow_redirects=False,
    )
    assert "#arg-" in r.headers["location"]
    arg_id = r.headers["location"].rsplit("#arg-", 1)[1]

    hook_id = re.search(r'id="sec-01".*?name="section-(\d+)"', page.text, re.S).group(1)
    client.post(
        f"/videos/{vid}/script",
        data={
            "action": "save",
            f"section-{hook_id}": "- Proponowane otwarcie: Czy warto czekać 18 lat?",
            f"arg-{arg_id}-observation": "Piękne lokacje",
            f"arg-{arg_id}-tone": "plus",
            f"arg-{arg_id}-footage": "[do nagrania] panorama dżungli",
        },
    )
    page = client.get(f"/videos/{vid}/script")
    assert "Piękne lokacje" in page.text
    assert "Do nagrania" in page.text

    sheet = client.get(f"/videos/{vid}/script/sheet")
    assert "Czy warto czekać 18 lat?" in sheet.text
    assert "Platforma:" not in sheet.text  # empty prompts are hidden

    md = client.get(f"/videos/{vid}/script.md")
    assert md.headers["content-type"].startswith("text/markdown")
    assert "Piękne lokacje" in md.text

    client.post(f"/videos/{vid}/delete")
    assert client.get(f"/videos/{vid}/script").status_code == 404


def test_research_flow(client, session, monkeypatch):
    import json

    from studio.research import assistant

    video = Video(title="Test pada", content_type=ContentType.ACCESSORY)
    session.add(video)
    session.commit()
    vid = video.id

    page = client.get(f"/videos/{vid}/research")
    assert page.status_code == 200
    assert "Cena w PLN i gdzie kupić w Polsce" in page.text

    r = client.post(
        f"/videos/{vid}/research",
        data={"title": "Własny pomiar baterii", "kind": "measurement", "status": "own"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert "Własny pomiar baterii" in client.get(f"/videos/{vid}/research").text

    def fake_run(question, video, settings, client=None, today=None):
        return assistant.AssistantResult(
            answer=assistant.AssistantAnswer.model_validate(
                json.loads(
                    '{"facts": [{"title": "Cena 199 zł", "source_url": "https://example.com"}]}'
                )
            ),
            input_tokens=10,
            output_tokens=10,
        )

    monkeypatch.setattr("studio.research.service.run_research", fake_run)
    r = client.post(
        f"/videos/{vid}/research/ask", data={"question": "cena"}, follow_redirects=False
    )
    assert "?run=" in r.headers["location"]
    page = client.get(r.headers["location"])
    assert "Cena 199 zł" in page.text
    assert "Dodano wpisy: 1" in page.text

    client.post(f"/videos/{vid}/script/create")
    assert client.get(f"/videos/{vid}/script").status_code == 200
