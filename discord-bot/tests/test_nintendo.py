import urllib.parse

import pytest

from gamebot import nintendo_service
from gamebot.crypto import TokenCipher
from gamebot.nintendo import NintendoError, parse_play_history, parse_redirect, start_login
from gamebot.nintendo_service import NintendoService

SAMPLE = {
    "playHistories": [
        {
            "titleId": "0100000000010000",
            "titleName": "Super Mario Odyssey",
            "platform": "Nintendo Switch",
            "imageUrl": "",
            "firstPlayedAt": "2024-01-01T10:00:00+01:00",
            "lastPlayedAt": "2026-12-20T21:00:00+01:00",
            "totalPlayedDays": 40,
            "totalPlayedMinutes": 3000,
        },
        {
            "titleId": "01007EF00011E000",
            "titleName": "The Legend of Zelda: Breath of the Wild",
            "platform": "Nintendo Switch",
            "imageUrl": "",
            "firstPlayedAt": "2023-01-01T10:00:00+01:00",
            "lastPlayedAt": "2026-11-01T21:00:00+01:00",
            "totalPlayedDays": 100,
            "totalPlayedMinutes": 9000,
        },
    ],
    "recentPlayHistories": [
        {
            "playedDate": "2026-12-20T00:00:00+01:00",
            "dailyPlayHistories": [
                {"titleId": "0100000000010000", "titleName": "Super Mario Odyssey", "totalPlayedMinutes": 90}
            ],
        }
    ],
}


def test_login_url_and_redirect():
    url, pending = start_login()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["client_id"] == ["5c38e31cd085304b"]
    assert query["session_token_code_challenge_method"] == ["S256"]
    link = f"npf5c38e31cd085304b://auth#session_token_code=abc&state={pending.state}&session_state=x"
    assert parse_redirect(link, pending) == "abc"
    with pytest.raises(NintendoError):
        parse_redirect("https://accounts.nintendo.com/whatever", pending)
    with pytest.raises(NintendoError):
        parse_redirect("npf5c38e31cd085304b://auth#session_token_code=abc&state=other", pending)


def test_parse_play_history():
    games, daily = parse_play_history(SAMPLE)
    assert [g.title_name for g in games] == ["Super Mario Odyssey", "The Legend of Zelda: Breath of the Wild"]
    assert daily[0].day == "2026-12-20" and daily[0].minutes == 90


async def test_sync_leaderboard_and_badge(db, tmp_path, monkeypatch):
    calls = {"n": 0}

    async def fake_fetch(client, token):
        assert token == "secret-session"
        calls["n"] += 1
        data = {**SAMPLE}
        if calls["n"] > 1:  # a new game appears on the second sync
            data = {
                **SAMPLE,
                "playHistories": SAMPLE["playHistories"]
                + [
                    {
                        "titleId": "NEW",
                        "titleName": "Pikmin 4",
                        "totalPlayedMinutes": 30,
                        "lastPlayedAt": "2026-12-21T10:00:00+01:00",
                    }
                ],
            }
        return data

    monkeypatch.setattr(nintendo_service, "fetch_play_history", fake_fetch)
    service = NintendoService(db, TokenCipher("", "fallback-secret"), tmp_path / "covers")
    await service.link(10, "secret-session")
    stored = await db.fetchval("SELECT session_token FROM nintendo_accounts WHERE user_id=10")
    assert "secret-session" not in stored  # encrypted at rest

    first = await service.sync(10)
    assert first.first_sync and first.games == 2 and first.new_titles == []
    second = await service.sync(10)
    assert second.new_titles == ["Pikmin 4"]

    assert await service.totals(10) == (12030, 3)
    board = await service.leaderboard([10, 11], "all")
    assert board[0]["user_id"] == 10 and board[0]["minutes"] == 12030
    await service.set_public(10, False)
    assert await service.leaderboard([10], "all") == []
    await service.set_public(10, True)

    recent = await service.recent_games(10, 2)
    assert recent[0]["title_name"] == "Pikmin 4"
    png = await service.badge(10, "Kuba", None)
    assert png.startswith(b"\x89PNG")
    await service.unlink(10)
    assert await service.account(10) is None
    await service.close()
