import json
from types import SimpleNamespace

from sqlmodel import select

from studio.config import Settings
from studio.models import (
    Argument,
    AssistantMode,
    AssistantRun,
    ContentType,
    ResearchItem,
    ResearchStatus,
    Video,
)
from studio.scripts import assistant
from studio.scripts import service as scripts

SETTINGS = Settings(model="test-model")


def text_response(text, stop_reason="end_turn"):
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=2000, output_tokens=500, server_tool_use=None),
    )


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


OUTLINE = {
    "sections": [
        {"key": "03", "body": "- Główna pętla rozgrywki – co robimy przez większość czasu: "
         "eksploracja i walka\n- Pierwsze wrażenia: ociężała walka [do sprawdzenia]"},
        {"key": "08", "body": "- [ ] nie powinno się zapisać"},
        {"key": "42", "body": "nieznana sekcja"},
    ],
    "arguments": [
        {"section_key": "05", "tone": "minus", "observation": "Rozmyty obraz w handheldzie",
         "example": "las w 2. rozdziale", "conclusion": "kompromis dla grających mobilnie",
         "footage": "[do nagrania] ta sama scena w handheldzie i w docku"},
        {"section_key": "02", "tone": "plus", "observation": "Świetna muzyka"},
    ],
    "questions": ["Ile godzin grałeś w docku?"],
}  # fmt: skip

HOOKS = {
    "theses": [
        {"thesis": "Ładny port, ale handheld płaci za płynność",
         "guiding_question": "Ile można poświęcić w imię płynności?", "why": "..."}
    ],
    "hooks": [
        {"direction": "konflikt", "text": "Ta gra działa płynnie. Tylko czy to wystarczy?",
         "promise": "odpowiem, komu ten kompromis przeszkadza",
         "footage": "las w handheldzie", "payoff": "werdykt odpowie na pytanie"},
        {"direction": "osobista historia", "text": "Grałem w to w pociągu."},
    ],
}  # fmt: skip


def make_video(session, content_type=ContentType.GAME_REVIEW):
    video = Video(title="Recenzja X", content_type=content_type, game_title="X")
    session.add(video)
    session.commit()
    session.refresh(video)
    scripts.create_script(session, video)
    return video


def test_system_prompt_follows_template_and_type():
    prompt = assistant.system_prompt(AssistantMode.OUTLINE, ContentType.GAME_REVIEW)
    assert "05. Aspekty techniczne" in prompt and "ma karty argumentów" in prompt
    assert "frame pacing" in prompt
    assert "Nie wymyślaj liczb" in prompt
    accessory_qa = assistant.system_prompt(AssistantMode.QA, ContentType.ACCESSORY)
    assert "ujawnione źródło sprzętu" in accessory_qa
    assert "{extra}" not in accessory_qa


def test_user_message_includes_script_research_and_notes(session):
    video = make_video(session)
    session.add(
        ResearchItem(
            video_id=video.id,
            title="Cena 299 zł",
            status=ResearchStatus.TO_CHECK,
            source_url="https://example.com",
        )
    )
    session.commit()
    run_client = FakeClient(text_response(json.dumps(OUTLINE)))
    assistant.run_assistant(
        session, video, AssistantMode.OUTLINE, "las rozmyty", SETTINGS, run_client
    )
    user = run_client.calls[0]["messages"][0]["content"]
    assert "## 05. Aspekty techniczne" in user
    assert "[do sprawdzenia] Cena 299 zł" in user
    assert "las rozmyty" in user
    assert "tools" not in run_client.calls[0]


def test_outline_run_is_stored_not_applied(session):
    video = make_video(session)
    run = assistant.run_assistant(
        session,
        video,
        AssistantMode.OUTLINE,
        "notatki",
        SETTINGS,
        FakeClient(text_response("Oto:\n```json\n" + json.dumps(OUTLINE) + "\n```")),
    )
    assert run.error is None and run.applied_at is None
    assert run.cost_usd > 0
    script = scripts.load_script(session, video)
    assert "ociężała" not in script.section("03").row.body
    assert session.exec(select(Argument)).all() == []


def test_apply_outline_writes_only_accepted(session):
    video = make_video(session)
    run = assistant.run_assistant(
        session,
        video,
        AssistantMode.OUTLINE,
        "notatki",
        SETTINGS,
        FakeClient(text_response(json.dumps(OUTLINE))),
    )
    answer = assistant.load_answer(run)
    script = scripts.load_script(session, video)
    changes = assistant.section_changes(script, answer)
    assert [c.known for c in changes] == [True, False, False]

    original_08 = script.section("08").row.body
    count = assistant.apply_outline(session, script, answer, {"03", "08", "42"}, {0})
    assert count == 2
    script = scripts.load_script(session, video)
    assert "ociężała walka [do sprawdzenia]" in script.section("03").row.body
    assert script.section("08").row.body == original_08
    cards = script.section("05").arguments
    assert len(cards) == 1 and cards[0].tone.value == "minus"
    assert cards[0].footage.startswith("[do nagrania]")
    # The second card was not accepted.
    assert len(session.exec(select(Argument)).all()) == 1


def test_argument_without_card_section_goes_to_first_card_section(session):
    video = make_video(session)
    script = scripts.load_script(session, video)
    target = assistant.argument_target(script, "02")
    assert target is not None and target.template.has_arguments


def test_apply_hooks_fills_prompts(session):
    video = make_video(session)
    run = assistant.run_assistant(
        session,
        video,
        AssistantMode.HOOKS,
        "",
        SETTINGS,
        FakeClient(text_response(json.dumps(HOOKS))),
    )
    script = scripts.load_script(session, video)
    assistant.apply_hooks(session, script, assistant.load_answer(run), 0, 0)
    script = scripts.load_script(session, video)
    thesis = script.section("00").row.body
    assert "- Teza (robocza / ostateczna): Ładny port" in thesis
    assert "- Pytanie przewodnie: Ile można poświęcić" in thesis
    hook = script.section("01").row.body
    assert "- Proponowane otwarcie (gotowe zdanie lub dwa): Ta gra działa płynnie." in hook
    assert "- Materiał wideo na otwarcie: las w handheldzie" in hook
    assert hook.count("Proponowane otwarcie") == 1


def test_set_prompt_value_appends_when_missing():
    assert assistant.set_prompt_value("- A: 1", "Teza", "x") == "- A: 1\n- Teza: x"
    assert assistant.set_prompt_value("- Teza: stara", "Teza", "nowa") == "- Teza: nowa"


def test_invalid_answer_is_repaired_once_then_raw_kept(session):
    video = make_video(session)
    client = FakeClient(text_response("nie JSON"), text_response("dalej nie"))
    run = assistant.run_assistant(session, video, AssistantMode.QA, "", SETTINGS, client)
    assert len(client.calls) == 2
    assert run.error and run.raw_response == "nie JSON"
    assert run.result_json is None


def test_web_flow(client, session, monkeypatch):
    r = client.post(
        "/videos", data={"title": "Recenzja Y", "content_type": "game_review", "stage": "idea"},
        follow_redirects=False,
    )  # fmt: skip
    vid = int(r.headers["location"].rsplit("/", 1)[1])
    assert client.get(f"/videos/{vid}/assistant").status_code == 200

    answers = {"outline": OUTLINE, "hooks": HOOKS, "qa": {
        "items": [{"criterion": "Czy hook i werdykt się domykają?", "ok": False,
                   "comment": "Werdykt nie odpowiada na pytanie z hooka", "section_key": "07"}],
        "summary": "Dopracuj werdykt."}}  # fmt: skip

    def fake_ask(system, user, model, settings, client=None, tools=None):
        from studio.llm import LLMResult

        mode = next(m for m, cls in assistant.ANSWER_MODELS.items() if cls is model)
        return LLMResult(answer=model.model_validate(answers[mode.value]), input_tokens=5)

    monkeypatch.setattr("studio.scripts.assistant.llm.ask_json", fake_ask)

    # Outline needs notes.
    r = client.post(f"/videos/{vid}/assistant", data={"mode": "outline", "notes": ""})
    assert r.status_code == 422

    r = client.post(
        f"/videos/{vid}/assistant",
        data={"mode": "outline", "notes": "las rozmyty"},
        follow_redirects=False,
    )
    location = r.headers["location"]
    page = client.get(location).text
    assert "Ile godzin grałeś w docku?" in page
    assert "Rozmyty obraz w handheldzie" in page
    r = client.post(
        location + "/apply", data={"section": ["03"], "argument": ["0"]}, follow_redirects=False
    )
    assert r.status_code == 303
    script_page = client.get(f"/videos/{vid}/script").text
    assert "Rozmyty obraz w handheldzie" in script_page
    run_id = int(location.rsplit("/", 1)[1])
    assert session.get(AssistantRun, run_id).applied_at is not None

    r = client.post(f"/videos/{vid}/assistant", data={"mode": "hooks"}, follow_redirects=False)
    page = client.get(r.headers["location"]).text
    assert "osobista historia" in page
    client.post(r.headers["location"] + "/apply", data={"thesis": "", "hook": "1"})
    assert "Grałem w to w pociągu." in client.get(f"/videos/{vid}/script").text

    r = client.post(f"/videos/{vid}/assistant", data={"mode": "qa"}, follow_redirects=False)
    page = client.get(r.headers["location"]).text
    assert "Werdykt nie odpowiada" in page
    assert client.post(r.headers["location"] + "/apply").status_code == 422

    # Deleting the video removes its assistant runs.
    client.post(f"/videos/{vid}/delete")
    assert session.exec(select(AssistantRun)).all() == []


THUMB = {
    "concepts": [
        {"name": "Rozmyty handheld", "composition": "konsola po lewej, twarz po prawej",
         "main_visual": "Switch 2 z rozmytym kadrem lasu", "text": "PŁYNNIE?",
         "face": "zdziwienie", "colors": "czerwony i czarny",
         "footage": "[do nagrania] zdjęcie konsoli z lasem na ekranie", "why": "pasuje do hooka"}
    ],
    "tips": ["Sprawdź na telefonie"],
}  # fmt: skip


def test_thumbnail_needs_script_content_and_saves_choice(client, session, monkeypatch):
    r = client.post(
        "/videos", data={"title": "Recenzja T", "content_type": "game_review", "stage": "idea"},
        follow_redirects=False,
    )  # fmt: skip
    vid = int(r.headers["location"].rsplit("/", 1)[1])
    assert "disabled" in client.get(f"/videos/{vid}/assistant").text
    assert client.post(f"/videos/{vid}/assistant", data={"mode": "thumbnail"}).status_code == 422

    video = session.get(Video, vid)
    scripts.create_script(session, video)
    script = scripts.load_script(session, video)
    hook = script.section("01")
    scripts.save_form(session, script, {f"section-{hook.row.id}": "- Proponowane otwarcie: Hej"})

    def fake_ask(system, user, model, settings, client=None, **kwargs):
        from studio.llm import LLMResult

        assert "miniaturki" in system
        return LLMResult(answer=model.model_validate(THUMB))

    monkeypatch.setattr("studio.scripts.assistant.llm.ask_json", fake_ask)
    r = client.post(f"/videos/{vid}/assistant", data={"mode": "thumbnail"}, follow_redirects=False)
    location = r.headers["location"]
    page = client.get(location).text
    assert "PŁYNNIE?" in page and "Sprawdź na telefonie" in page
    client.post(location + "/apply", data={"concept": "0"})

    session.expire_all()
    video = session.get(Video, vid)
    assert "Miniatura: Rozmyty handheld" in video.notes
    assert "- Tekst: PŁYNNIE?" in video.notes
    script = scripts.load_script(session, video)
    assert "- [ ] Miniatura (Rozmyty handheld): [do nagrania]" in script.section("08").row.body


TITLES = {
    "titles": [
        {"title": "Hollow Kingdom na Switch 2: płynnie, ale za jaką cenę?",
         "angle": "pytanie z hooka", "why": "dla grających w handheldzie",
         "thumbnail": "Rozmyty handheld"},
        {"title": "Hollow Kingdom – najlepszy boss tego roku", "angle": "mocna opinia"},
        {"title": "Hollow Kingdom: dock czy handheld?", "angle": "porównanie"},
    ],
    "tips": ["Testuj z tą samą miniaturą"],
}  # fmt: skip


def test_titles_flow_saves_chosen_titles(client, session, monkeypatch):
    r = client.post(
        "/videos", data={"title": "Recenzja H", "content_type": "game_review", "stage": "idea"},
        follow_redirects=False,
    )  # fmt: skip
    vid = int(r.headers["location"].rsplit("/", 1)[1])
    assert client.post(f"/videos/{vid}/assistant", data={"mode": "titles"}).status_code == 422

    video = session.get(Video, vid)
    scripts.create_script(session, video)
    script = scripts.load_script(session, video)
    hook = script.section("01")
    scripts.save_form(session, script, {f"section-{hook.row.id}": "- Proponowane otwarcie: Hej"})

    def fake_ask(system, user, model, settings, client=None, **kwargs):
        from studio.llm import LLMResult

        assert "testu A/B" in system
        return LLMResult(answer=model.model_validate(TITLES))

    monkeypatch.setattr("studio.scripts.assistant.llm.ask_json", fake_ask)
    r = client.post(f"/videos/{vid}/assistant", data={"mode": "titles"}, follow_redirects=False)
    location = r.headers["location"]
    page = client.get(location).text
    assert "dock czy handheld?" in page and "pytanie z hooka" in page
    client.post(location + "/apply", data={"title": ["0", "2"]})

    session.expire_all()
    notes = session.get(Video, vid).notes
    assert "Tytuły do testu A/B:" in notes
    assert "1. Hollow Kingdom na Switch 2: płynnie, ale za jaką cenę? (pytanie z hooka)" in notes
    assert "2. Hollow Kingdom: dock czy handheld? (porównanie)" in notes
    assert "najlepszy boss" not in notes
