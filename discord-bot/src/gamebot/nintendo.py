"""Nintendo account play history client.

Uses the same (undocumented) endpoints as the Nintendo Store app: the user logs in on
Nintendo's own page and hands us the ``npf…://auth#…`` link, which we exchange for a long-lived
session token (~2 years). With it we fetch per-title play time (total minutes, days, first/last
played) and the last 7 days day-by-day. Read-only; we never see the password.

Nintendo can change these endpoints at any time.
"""

import base64
import hashlib
import os
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime

import httpx

CLIENT_ID = "5c38e31cd085304b"  # Nintendo Store app
REDIRECT_URI = f"npf{CLIENT_ID}://auth"
SCOPE = "openid user user.mii user.email user.links[].id"
ACCOUNTS = "https://accounts.nintendo.com/connect/1.0.0"
PLAY_HISTORY_URL = "https://app-api.znej.nintendo.com/api/v2.0/users/me/play_histories"
USER_AGENT = "gamebot-discord/1.0"


class NintendoError(Exception):
    pass


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@dataclass
class PendingLogin:
    verifier: str
    state: str
    created: float = field(default_factory=time.time)

    @property
    def expired(self) -> bool:
        return time.time() - self.created > 15 * 60


def start_login() -> tuple[str, PendingLogin]:
    """Return the Nintendo login URL and the PKCE secrets needed to finish it."""
    verifier = _b64url(os.urandom(32))
    state = _b64url(os.urandom(36))
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    url = f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode(
        {
            "state": state,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "scope": SCOPE,
            "response_type": "session_token_code",
            "session_token_code_challenge": challenge,
            "session_token_code_challenge_method": "S256",
        }
    )
    return url, PendingLogin(verifier, state)


def parse_redirect(link: str, pending: PendingLogin) -> str:
    """Extract the session_token_code from the copied ``npf…://auth#…`` link."""
    link = link.strip()
    if not link.startswith(REDIRECT_URI + "#"):
        raise NintendoError(
            "To nie jest właściwy link. Skopiuj adres przycisku „Wybierz tę osobę” (prawy klik → Kopiuj adres linku), "
            f"powinien zaczynać się od `{REDIRECT_URI}#`."
        )
    fragment = urllib.parse.parse_qs(link.split("#", 1)[1])
    if fragment.get("state", [None])[0] != pending.state:
        raise NintendoError("Ten link pochodzi z innego logowania. Użyj ponownie /nintendo polacz.")
    code = fragment.get("session_token_code", [None])[0]
    if not code:
        raise NintendoError("W linku brakuje kodu logowania.")
    return code


async def exchange_session_token(client: httpx.AsyncClient, code: str, pending: PendingLogin) -> str:
    resp = await client.post(
        f"{ACCOUNTS}/api/session_token",
        data={"client_id": CLIENT_ID, "session_token_code": code, "session_token_code_verifier": pending.verifier},
        headers={"User-Agent": USER_AGENT},
    )
    if resp.status_code != 200:
        raise NintendoError("Nintendo odrzuciło link (jest jednorazowy i ważny kilka minut). Spróbuj ponownie.")
    return resp.json()["session_token"]


async def get_access_token(client: httpx.AsyncClient, session_token: str) -> str:
    resp = await client.post(
        f"{ACCOUNTS}/api/token",
        json={
            "client_id": CLIENT_ID,
            "session_token": session_token,
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer-session-token",
        },
        headers={"User-Agent": USER_AGENT},
    )
    if resp.status_code != 200:
        raise NintendoError("Logowanie do Nintendo wygasło. Połącz konto ponownie: /nintendo polacz.")
    return resp.json()["access_token"]


async def fetch_play_history(client: httpx.AsyncClient, session_token: str, locale: str = "en-US") -> dict:
    token = await get_access_token(client, session_token)
    resp = await client.get(
        PLAY_HISTORY_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "gentry-locale": locale,
            "User-Agent": USER_AGENT,
        },
    )
    if resp.status_code != 200:
        raise NintendoError(f"Nintendo nie zwróciło historii gier (HTTP {resp.status_code}).")
    return resp.json()


@dataclass
class GameRecord:
    title_id: str
    title_name: str
    platform: str
    image_url: str
    total_minutes: int
    total_days: int
    first_played: str | None
    last_played: str | None


@dataclass
class DailyRecord:
    title_id: str
    title_name: str
    image_url: str
    day: str  # YYYY-MM-DD
    minutes: int


def parse_play_history(data: dict) -> tuple[list[GameRecord], list[DailyRecord]]:
    games = []
    for item in data.get("playHistories") or []:
        if not item.get("titleId"):
            continue
        games.append(
            GameRecord(
                title_id=str(item["titleId"]),
                title_name=item.get("titleName") or "Nieznana gra",
                platform=item.get("platform") or item.get("deviceType") or "",
                image_url=item.get("imageUrl") or "",
                total_minutes=int(item.get("totalPlayedMinutes") or 0),
                total_days=int(item.get("totalPlayedDays") or 0),
                first_played=item.get("firstPlayedAt"),
                last_played=item.get("lastPlayedAt"),
            )
        )
    daily = []
    for day in data.get("recentPlayHistories") or []:
        date = (day.get("playedDate") or "")[:10]
        for item in day.get("dailyPlayHistories") or []:
            minutes = int(item.get("totalPlayedMinutes") or 0)
            if date and item.get("titleId") and minutes > 0:
                daily.append(
                    DailyRecord(
                        title_id=str(item["titleId"]),
                        title_name=item.get("titleName") or "Nieznana gra",
                        image_url=item.get("imageUrl") or "",
                        day=date,
                        minutes=minutes,
                    )
                )
    return games, daily


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
