"""Network clients for YouTube (RSS, no key needed) and Twitch (Helix). No Discord imports."""

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import httpx

ATOM = "{http://www.w3.org/2005/Atom}"
YT = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA = "{http://search.yahoo.com/mrss/}"
CHANNEL_ID_RE = re.compile(r"UC[\w-]{22}")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; gamebot/1.0)", "Accept-Language": "pl,en;q=0.8"}


@dataclass
class Video:
    id: str
    title: str
    url: str
    author: str
    published: str
    thumbnail: str | None


def parse_youtube_feed(xml_text: str) -> list[Video]:
    root = ET.fromstring(xml_text)
    videos = []
    for entry in root.findall(f"{ATOM}entry"):
        vid = entry.findtext(f"{YT}videoId") or ""
        link = entry.find(f"{ATOM}link")
        thumb = entry.find(f"{MEDIA}group/{MEDIA}thumbnail")
        videos.append(
            Video(
                id=vid,
                title=entry.findtext(f"{ATOM}title") or "",
                url=(link.get("href") if link is not None else None) or f"https://www.youtube.com/watch?v={vid}",
                author=entry.findtext(f"{ATOM}author/{ATOM}name") or "",
                published=entry.findtext(f"{ATOM}published") or "",
                thumbnail=thumb.get("url") if thumb is not None else None,
            )
        )
    return videos


async def fetch_youtube_videos(client: httpx.AsyncClient, channel_id: str) -> list[Video]:
    resp = await client.get(
        "https://www.youtube.com/feeds/videos.xml", params={"channel_id": channel_id}, headers=HEADERS
    )
    resp.raise_for_status()
    return parse_youtube_feed(resp.text)


async def resolve_youtube_channel(client: httpx.AsyncClient, text: str) -> str | None:
    """Accept a UC… id, a channel URL or an @handle and return the UC… id."""
    text = text.strip()
    if match := CHANNEL_ID_RE.fullmatch(text):
        return match.group(0)
    if "/channel/" in text and (match := CHANNEL_ID_RE.search(text)):
        return match.group(0)
    handle = text.rsplit("/", 1)[-1] if "youtube.com" in text else text
    if not handle.startswith("@"):
        handle = "@" + handle
    resp = await client.get(f"https://www.youtube.com/{handle}", headers=HEADERS, follow_redirects=True)
    if resp.status_code != 200:
        return None
    for pattern in (
        r'"externalId":"(UC[\w-]{22})"',
        r'<meta itemprop="identifier" content="(UC[\w-]{22})"',
        r'"channelId":"(UC[\w-]{22})"',
    ):
        if match := re.search(pattern, resp.text):
            return match.group(1)
    return None


async def youtube_subscriber_count(client: httpx.AsyncClient, api_key: str, channel_id: str) -> int | None:
    if not api_key:
        return None
    resp = await client.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params={"part": "statistics", "id": channel_id, "key": api_key},
    )
    if resp.status_code != 200:
        return None
    items = resp.json().get("items") or []
    if not items:
        return None
    return int(items[0]["statistics"].get("subscriberCount", 0))


@dataclass
class Stream:
    id: str
    login: str
    name: str
    title: str
    game: str
    thumbnail: str


class TwitchClient:
    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str | None = None
        self._expires = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def _get_token(self, client: httpx.AsyncClient) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        resp = await client.post(
            "https://id.twitch.tv/oauth2/token",
            params={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._expires = time.time() + data.get("expires_in", 3600)
        return self._token

    async def live_streams(self, client: httpx.AsyncClient, logins: list[str]) -> dict[str, Stream]:
        if not logins:
            return {}
        token = await self._get_token(client)
        result: dict[str, Stream] = {}
        for i in range(0, len(logins), 100):
            batch = logins[i : i + 100]
            resp = await client.get(
                "https://api.twitch.tv/helix/streams",
                params=[("user_login", login) for login in batch],
                headers={"Client-Id": self.client_id, "Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            for item in resp.json().get("data", []):
                login = item["user_login"].lower()
                result[login] = Stream(
                    id=item["id"],
                    login=login,
                    name=item["user_name"],
                    title=item["title"],
                    game=item.get("game_name") or "",
                    thumbnail=item["thumbnail_url"].replace("{width}", "1280").replace("{height}", "720"),
                )
        return result
