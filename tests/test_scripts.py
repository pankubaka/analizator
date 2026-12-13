from sqlmodel import select

from studio.models import Argument, ContentType, Stage, Tone, Video
from studio.scripts import service
from studio.scripts.templates import TEMPLATES


def make_video(session, content_type=ContentType.GAME_REVIEW):
    video = Video(title="Recenzja X", content_type=content_type, game_title="X")
    session.add(video)
    session.commit()
    session.refresh(video)
    return video


def test_templates_have_unique_keys_and_production_sections():
    for template in TEMPLATES.values():
        keys = [s.key for s in template.sections]
        assert len(keys) == len(set(keys)), template.key
        assert {"08", "09"} <= set(keys)
        assert any(s.has_arguments for s in template.sections)


def test_game_review_follows_skill_order():
    keys = [s.key for s in TEMPLATES[ContentType.GAME_REVIEW].sections]
    assert keys == ["00", "01", "02", "03", "04", "05", "06", "07", "08", "09"]


def test_create_script_is_idempotent_and_prefills_prompts(session):
    video = make_video(session)
    service.create_script(session, video)
    service.create_script(session, video)

    script = service.load_script(session, video)
    assert len(script.sections) == 10
    assert "- Platforma: " in script.section("00").row.body
    assert script.section("08").row.body.startswith("- [ ] Gameplay ilustrujący zalety")


def test_save_form_and_argument_actions(session):
    video = make_video(session)
    service.create_script(session, video)
    script = service.load_script(session, video)
    analysis = script.section("04")

    first = service.add_argument(session, script, analysis.row.id)
    second = service.add_argument(session, script, analysis.row.id)
    service.save_form(
        session,
        script,
        {
            f"section-{script.section('01').row.id}": "- Proponowane otwarcie: Czy da się?",
            f"arg-{first.id}-observation": "Spadki klatek w mieście",
            f"arg-{first.id}-example": "Rynek w rozdziale 3",
            f"arg-{first.id}-conclusion": "Psuje eksplorację",
            f"arg-{first.id}-footage": "[do nagrania] przejście przez rynek w docku",
            f"arg-{first.id}-tone": "minus",
            f"arg-{second.id}-observation": "Świetna muzyka",
        },
    )
    service.move_argument(session, script, second.id, -1)

    script = service.load_script(session, video)
    args = script.section("04").arguments
    assert [a.id for a in args] == [second.id, first.id]
    assert args[1].tone == Tone.MINUS and args[1].is_complete
    assert not args[0].is_complete

    service.delete_argument(session, script, second.id)
    assert [a.id for a in service.load_script(session, video).section("04").arguments] == [first.id]


def test_markers_shots_and_checks(session):
    video = make_video(session)
    service.create_script(session, video)
    script = service.load_script(session, video)
    s00 = script.section("00")
    s00.row.body = "- Cena: [do sprawdzenia] eShop PL\n- Teza: port broni się"
    argument = Argument(
        section_id=script.section("05").row.id,
        position=0,
        observation="Input lag",
        example="Walka z bossem",
        conclusion="Mniej responsywnie",
        footage="[do nagrania] pad i ekran w jednym kadrze",
    )
    session.add(argument)
    session.commit()
    script = service.load_script(session, video)

    markers = service.open_markers(script)
    assert [m.kind for m in markers] == ["sprawdzenia", "nagrania"]
    assert markers[1].text.startswith("Input lag:")

    shots = service.shot_list(script)
    assert shots[0].from_argument and "pad i ekran" in shots[0].text
    assert any(s.text == "Materiał na miniaturę" for s in shots)

    checks = {c.label: c.ok for c in service.checks(script)}
    assert checks["Teza zapisana"] is True
    assert checks["Hook zapisany"] is False
    assert checks["Wszystkie argumenty mają 4 pola"] is True

    # Marking footage done closes its marker and the shot.
    argument.footage_done = True
    session.add(argument)
    session.commit()
    script = service.load_script(session, video)
    assert [m.kind for m in service.open_markers(script)] == ["sprawdzenia"]
    assert service.shot_list(script)[0].done


def test_checkbox_pattern():
    assert service.CHECKBOX_RE.match("- [x] Przebitki konsoli").group(1) == "x"
    assert service.CHECKBOX_RE.match("- [ ] Miniatura").group(2) == "Miniatura"
    assert service.CHECKBOX_RE.match("- Miniatura") is None


def test_cheat_sheet_drops_empty_prompts():
    body = "- Platforma: \n- Gra w jednym zdaniu: Metroid w nowym wydaniu\nwolny tekst"
    assert service.cheat_sheet_lines(body) == [
        "Gra w jednym zdaniu: Metroid w nowym wydaniu",
        "wolny tekst",
    ]


def test_markdown_export(session):
    video = make_video(session, ContentType.ACCESSORY)
    service.create_script(session, video)
    script = service.load_script(session, video)
    service.add_argument(session, script, script.section("04").row.id)
    md = service.to_markdown(service.load_script(session, video))
    assert md.startswith("# Recenzja X")
    assert "## 04. Testy w codziennym użyciu" in md
    assert "Gdzie to widać: [do nagrania]" in md


def test_delete_script(session):
    video = make_video(session, ContentType.OPINION)
    service.create_script(session, video)
    script = service.load_script(session, video)
    service.add_argument(session, script, script.section("03").row.id)
    service.delete_script(session, video)
    assert service.load_script(session, video) is None
    assert session.exec(select(Argument)).all() == []


def test_accessory_disclosure_check(session):
    video = make_video(session, ContentType.ACCESSORY)
    service.create_script(session, video)
    script = service.load_script(session, video)
    labels = {c.label: c.ok for c in service.checks(script)}
    assert labels["Ujawnienie źródła sprzętu w werdykcie"] is False

    verdict = script.section("07")
    verdict.row.body = verdict.row.body.replace(
        "- Ujawnienie (sprzęt do testów, bez wglądu, bez prowizji / kupione samodzielnie): ",
        "- Ujawnienie (sprzęt do testów, bez wglądu, bez prowizji / kupione samodzielnie): "
        "dostałem od Jsaux do testów, bez wglądu",
    )
    labels = {c.label: c.ok for c in service.checks(script)}
    assert labels["Ujawnienie źródła sprzętu w werdykcie"] is True


def test_disclosure_check_only_for_accessories(session):
    video = make_video(session)
    service.create_script(session, video)
    labels = [c.label for c in service.checks(service.load_script(session, video))]
    assert "Ujawnienie źródła sprzętu w werdykcie" not in labels


def test_outline_content_moves_early_video_to_script_stage(session):
    video = Video(title="Recenzja Z", content_type=ContentType.GAME_REVIEW, stage=Stage.RESEARCH)
    session.add(video)
    session.commit()
    session.refresh(video)
    service.create_script(session, video)
    script = service.load_script(session, video)
    # The empty template (incl. the prefilled shot checklist) is not content yet.
    assert not service.has_content(script)
    assert not service.promote_to_script_stage(session, script)
    assert video.stage == Stage.RESEARCH

    hook = script.section("01")
    service.save_form(
        session, script, {f"section-{hook.row.id}": "- Proponowane otwarcie: Czy to działa?"}
    )
    assert service.promote_to_script_stage(session, script)
    assert video.stage == Stage.SCRIPT


def test_later_stage_is_never_moved_back(session):
    video = Video(title="Recenzja W", content_type=ContentType.GAME_REVIEW, stage=Stage.EDITING)
    session.add(video)
    session.commit()
    session.refresh(video)
    service.create_script(session, video)
    script = service.load_script(session, video)
    argument = service.add_argument(session, script, script.section("04").row.id)
    argument.observation = "Coś"
    assert service.has_content(script)
    assert not service.promote_to_script_stage(session, script)
    assert video.stage == Stage.EDITING
