from types import SimpleNamespace

from fastapi.testclient import TestClient
from starlette.datastructures import FormData

from gamebot.crypto import TokenCipher
from gamebot.guild_config import LevelsConfig, WelcomeConfig
from gamebot.nintendo_service import NintendoService
from gamebot.web.app import create_app
from gamebot.web.forms import describe, parse


def test_forms_roundtrip_scalar_fields():
    specs = {s.name: s for s in describe(WelcomeConfig())}
    assert specs["channel_id"].kind == "channel"
    assert specs["auto_role_ids"].kind == "roles"
    assert specs["message"].kind == "text"
    form = FormData(
        [
            ("enabled", "on"),
            ("channel_id", "123"),
            ("message", "Hej {user}"),
            ("auto_role_ids", "1"),
            ("auto_role_ids", "2"),
        ]
    )
    data = WelcomeConfig.model_validate(parse(WelcomeConfig, form))
    assert data.enabled and data.channel_id == 123 and data.auto_role_ids == [1, 2]
    assert data.goodbye_enabled is False  # unchecked checkbox


def test_forms_nested_rows():
    form = FormData(
        [
            ("rewards.__count", "3"),
            ("rewards.0.level", "5"),
            ("rewards.0.role_id", "111"),
            ("rewards.1.level", "10"),
            ("rewards.1.role_id", "222"),
            ("rewards.1.__delete", "on"),
            ("rewards.2.level", ""),
            ("rewards.2.role_id", ""),
            ("xp_min", "10"),
            ("xp_max", ""),
        ]
    )
    cfg = LevelsConfig.model_validate(parse(LevelsConfig, form))
    assert [(r.level, r.role_id) for r in cfg.rewards] == [(5, 111)]
    assert cfg.xp_min == 10 and cfg.xp_max == 25  # blank falls back to default


def _app(settings, db, tmp_path):
    bot = SimpleNamespace(
        user=None,
        guilds=[],
        get_guild=lambda gid: None,
        get_user=lambda uid: None,
        is_ready=lambda: False,
        nintendo=NintendoService(db, TokenCipher("", "x" * 10), tmp_path),
    )
    return create_app(settings, db, bot)


async def test_public_pages(settings, db, tmp_path):
    with TestClient(_app(settings, db, tmp_path)) as client:
        assert client.get("/").status_code == 200
        assert client.get("/health").json() == {"ok": True, "discord": False}
        assert client.get("/badge/nintendo/123.png").status_code == 404
        resp = client.get("/dashboard", follow_redirects=False)
        assert resp.status_code in (302, 307) and resp.headers["location"] == "/login"
        resp = client.get("/guild/1", follow_redirects=False)
        assert resp.headers["location"] == "/login"


def _session_cookie(secret: str, data: dict) -> str:
    import json
    from base64 import b64encode

    from itsdangerous import TimestampSigner

    return TimestampSigner(secret).sign(b64encode(json.dumps(data).encode())).decode()


def _admin_app(settings, db, tmp_path):
    member = SimpleNamespace(id=5, guild_permissions=SimpleNamespace(administrator=True), display_name="Kuba")
    channel = SimpleNamespace(id=100, name="ogolny", category=None, position=0)
    role = SimpleNamespace(id=200, name="Gracz", managed=False, is_default=lambda: False)
    guild = SimpleNamespace(
        id=1,
        name="Serwer",
        member_count=1,
        premium_subscription_count=0,
        icon=None,
        members=[member],
        channels=[channel],
        roles=[role],
        owner_id=5,
        get_member=lambda uid: member if uid == 5 else None,
    )
    member.guild = guild
    bot = SimpleNamespace(
        user=None,
        guilds=[guild],
        get_guild=lambda gid: guild if gid == 1 else None,
        get_user=lambda uid: None,
        is_ready=lambda: True,
        nintendo=NintendoService(db, TokenCipher("", "x" * 10), tmp_path),
    )
    return create_app(settings, db, bot)


async def test_admin_can_view_and_save_settings(settings, db, tmp_path):
    from gamebot.guild_config import SECTION_LABELS

    app = _admin_app(settings, db, tmp_path)
    with TestClient(app) as client:
        client.cookies.set(
            "gamebot_session",
            _session_cookie(
                settings.session_secret, {"user": {"id": "5", "name": "Kuba", "avatar": None}, "csrf": "tok"}
            ),
        )
        assert "Serwer" in client.get("/dashboard").text
        assert client.get("/guild/1").status_code == 200
        for section in SECTION_LABELS:
            resp = client.get(f"/guild/1/{section}")
            assert resp.status_code == 200, section
        page = client.get("/guild/1/welcome").text
        assert "ogolny" in page and "@Gracz" in page

        resp = client.post(
            "/guild/1/welcome",
            data={"csrf": "tok", "enabled": "on", "channel_id": "100", "message": "Siema {user}"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        config = await db.get_config(1)
        assert config.welcome.channel_id == 100 and config.welcome.message == "Siema {user}"

        resp = client.post(
            "/guild/1/levels",
            data={"csrf": "tok", "rewards.__count": "1", "rewards.0.level": "5", "rewards.0.role_id": "200"},
            follow_redirects=False,
        )
        assert (await db.get_config(1)).levels.rewards[0].role_id == 200

        resp = client.post("/guild/1/welcome", data={"csrf": "wrong"})
        assert resp.status_code == 403
