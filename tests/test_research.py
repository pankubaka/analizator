import json
from datetime import date
from types import SimpleNamespace

from sqlmodel import select

from studio.config import Settings
from studio.models import (
    Argument,
    ContentType,
    ResearchItem,
    ResearchRun,
    ResearchStatus,
    Video,
)
from studio.research import service as research
from studio.research.assistant import extract_json, run_research
from studio.scripts import service as scripts

SETTINGS = Settings(model="test-model", research_max_searches=3)


def text_response(text, stop_reason="end_turn", searches=2):
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=1000,
            output_tokens=200,
            server_tool_use=SimpleNamespace(web_search_requests=searches),
        ),
    )


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


ANSWER = {
    "facts": [
        {
            "kind": "fact",
            "title": "Cena w eShopie",
            "content": "299 zł w polskim eShopie.",
            "source_url": "https://www.nintendo.com/pl-pl/",
            "source_name": "Nintendo",
        }
    ],
    "not_found": ["Cena w Media Expert"],
}


def make_video(session):
    video = Video(title="Recenzja Metroid", content_type=ContentType.GAME_REVIEW, game_title="X")
    session.add(video)
    session.commit()
    session.refresh(video)
    return video


def test_extract_json_handles_fences_and_bare_objects():
    assert extract_json("Oto wynik:\n```json\n" + json.dumps(ANSWER) + "\n```").facts[0].title
    assert extract_json("prefix " + json.dumps(ANSWER)).not_found == ["Cena w Media Expert"]


def test_run_research_sends_web_search_and_counts_cost(session):
    video = make_video(session)
    client = FakeClient(text_response(json.dumps(ANSWER)))
    result = run_research("cena", video, SETTINGS, client=client, today=date(2026, 12, 13))

    call = client.calls[0]
    assert call["model"] == "test-model"
    assert call["tools"][0]["type"] == "web_search_20260318"
    assert call["tools"][0]["max_uses"] == 3
    assert call["fallbacks"] == "default"
    assert "2026-12-13" in call["messages"][0]["content"]
    assert result.answer.facts[0].source_url.startswith("https://")
    assert result.web_searches == 2
    assert round(result.cost_usd(SETTINGS), 4) == round(0.002 + 0.002 + 0.02, 4)


def test_run_research_continues_pause_turn_and_repairs_json(session):
    video = make_video(session)
    client = FakeClient(
        text_response("szukam...", stop_reason="pause_turn"),
        text_response("Nie JSON, tylko tekst"),
        text_response(json.dumps(ANSWER), searches=0),
    )
    result = run_research("cena", video, SETTINGS, client=client)
    assert len(client.calls) == 3
    assert "tools" not in client.calls[2]  # repair call has no tools
    assert result.answer and result.error is None


def test_run_research_keeps_raw_text_when_repair_fails(session):
    video = make_video(session)
    client = FakeClient(text_response("bez jsona"), text_response("dalej bez"))
    result = run_research("cena", video, SETTINGS, client=client)
    assert result.answer is None
    assert result.raw_text == "bez jsona"
    assert "Nie udało się" in result.error


def test_refusal_is_reported(session):
    video = make_video(session)
    client = FakeClient(text_response("", stop_reason="refusal"))
    assert "odmówił" in run_research("x", video, SETTINGS, client=client).error


def test_ask_assistant_stores_items_to_check_and_logs_run(session):
    video = make_video(session)
    client = FakeClient(text_response(json.dumps(ANSWER)))
    run, _ = research.ask_assistant(session, video, "cena", SETTINGS, client=client)

    items = research.items_for_video(session, video)
    assert [i.title for i in items] == ["Cena w eShopie"]
    assert items[0].status == ResearchStatus.TO_CHECK and items[0].from_assistant
    assert run.items_added == 1 and run.cost_usd > 0
    assert session.exec(select(ResearchRun)).one().question == "cena"


def test_pin_to_argument_and_unpin_on_delete(session):
    video = make_video(session)
    scripts.create_script(session, video)
    script = scripts.load_script(session, video)
    argument = scripts.add_argument(session, script, script.section("04").row.id)
    argument.observation = "Spadki klatek"
    session.add(argument)
    session.commit()
    item = ResearchItem(video_id=video.id, title="Pomiar FPS")
    session.add(item)
    session.commit()

    assert research.argument_choices(session, video) == [(argument.id, "04. Spadki klatek")]
    research.set_pin(session, item, argument.id, video)
    assert research.items_by_argument(session, video)[argument.id][0].title == "Pomiar FPS"

    research.set_pin(session, item, 99999, video)  # foreign argument ids are ignored
    assert item.argument_id is None

    research.set_pin(session, item, argument.id, video)
    scripts.delete_argument(session, scripts.load_script(session, video), argument.id)
    session.refresh(item)
    assert item.argument_id is None
    assert session.get(Argument, argument.id) is None


def test_verified_gets_check_date():
    item = research.apply_form(
        ResearchItem(video_id=1, title="x"), {"title": "x", "status": "verified"}
    )
    assert item.checked_on == date.today()
