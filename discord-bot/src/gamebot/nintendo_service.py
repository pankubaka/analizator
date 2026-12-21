"""Storage, syncing and badge rendering for Nintendo play history (shared by the bot and the panel)."""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from gamebot import images
from gamebot.crypto import TokenCipher
from gamebot.db import Database
from gamebot.nintendo import fetch_play_history, parse_play_history, parse_timestamp
from gamebot.utils import now_ts

log = logging.getLogger(__name__)


@dataclass
class SyncResult:
    games: int
    new_titles: list[str]  # names of titles that appeared since the previous sync
    first_sync: bool


def format_day(value: str | None) -> str:
    ts = parse_timestamp(value)
    if ts is None:
        return "—"
    days = (datetime.now(UTC).date() - ts.astimezone(UTC).date()).days
    if days <= 0:
        return "dziś"
    if days == 1:
        return "wczoraj"
    if days < 7:
        return f"{days} dni temu"
    return ts.strftime("%d.%m.%Y")


class NintendoService:
    def __init__(self, db: Database, cipher: TokenCipher, cache_dir: Path):
        self.db = db
        self.cipher = cipher
        self.cache_dir = cache_dir
        self.http = httpx.AsyncClient(timeout=20)
        self._locks: dict[int, asyncio.Lock] = {}

    async def close(self) -> None:
        await self.http.aclose()

    # Accounts -------------------------------------------------------------------

    async def link(self, user_id: int, session_token: str) -> None:
        await self.db.execute(
            "INSERT INTO nintendo_accounts(user_id, session_token, linked_at) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET session_token=excluded.session_token, linked_at=excluded.linked_at, last_error=NULL",
            (user_id, self.cipher.encrypt(session_token), now_ts()),
        )

    async def unlink(self, user_id: int) -> None:
        for table in ("nintendo_accounts", "nintendo_games", "nintendo_daily"):
            await self.db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))  # noqa: S608 - fixed names

    async def account(self, user_id: int):
        return await self.db.fetchone("SELECT * FROM nintendo_accounts WHERE user_id=?", (user_id,))

    async def set_public(self, user_id: int, public: bool) -> None:
        await self.db.execute("UPDATE nintendo_accounts SET public=? WHERE user_id=?", (int(public), user_id))

    async def linked_user_ids(self) -> list[int]:
        return [r["user_id"] for r in await self.db.fetchall("SELECT user_id FROM nintendo_accounts")]

    # Sync -----------------------------------------------------------------------

    async def sync(self, user_id: int) -> SyncResult:
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            account = await self.account(user_id)
            if account is None:
                raise LookupError("not linked")
            token = self.cipher.decrypt(account["session_token"])
            if token is None:
                raise LookupError("token cannot be decrypted (ENCRYPTION_KEY changed?)")
            try:
                data = await fetch_play_history(self.http, token)
            except Exception as exc:
                await self.db.execute(
                    "UPDATE nintendo_accounts SET last_error=? WHERE user_id=?", (str(exc)[:300], user_id)
                )
                raise
            games, daily = parse_play_history(data)
            known = {
                r["title_id"]
                for r in await self.db.fetchall("SELECT title_id FROM nintendo_games WHERE user_id=?", (user_id,))
            }
            first_sync = account["last_sync"] is None
            for g in games:
                await self.db.execute(
                    "INSERT INTO nintendo_games(user_id, title_id, title_name, platform, image_url, total_minutes, total_days, first_played, last_played) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id, title_id) DO UPDATE SET title_name=excluded.title_name, "
                    "platform=excluded.platform, image_url=excluded.image_url, total_minutes=excluded.total_minutes, "
                    "total_days=excluded.total_days, first_played=excluded.first_played, last_played=excluded.last_played",
                    (
                        user_id,
                        g.title_id,
                        g.title_name,
                        g.platform,
                        g.image_url,
                        g.total_minutes,
                        g.total_days,
                        g.first_played,
                        g.last_played,
                    ),
                )
            for d in daily:
                await self.db.execute(
                    "INSERT INTO nintendo_daily(user_id, title_id, day, minutes) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id, title_id, day) DO UPDATE SET minutes=excluded.minutes",
                    (user_id, d.title_id, d.day, d.minutes),
                )
            # Keep 120 days of daily history (Nintendo only returns the last week, we accumulate).
            cutoff = (datetime.now(UTC) - timedelta(days=120)).strftime("%Y-%m-%d")
            await self.db.execute("DELETE FROM nintendo_daily WHERE user_id=? AND day < ?", (user_id, cutoff))
            await self.db.execute(
                "UPDATE nintendo_accounts SET last_sync=?, last_error=NULL WHERE user_id=?", (now_ts(), user_id)
            )
            new_titles = [] if first_sync else [g.title_name for g in games if g.title_id not in known]
            return SyncResult(len(games), new_titles, first_sync)

    # Queries ----------------------------------------------------------------------

    async def recent_games(self, user_id: int, limit: int = 5):
        return await self.db.fetchall(
            "SELECT * FROM nintendo_games WHERE user_id=? ORDER BY last_played DESC LIMIT ?", (user_id, limit)
        )

    async def top_games(self, user_id: int, limit: int = 5):
        return await self.db.fetchall(
            "SELECT * FROM nintendo_games WHERE user_id=? ORDER BY total_minutes DESC LIMIT ?", (user_id, limit)
        )

    async def totals(self, user_id: int) -> tuple[int, int]:
        row = await self.db.fetchone(
            "SELECT COALESCE(SUM(total_minutes), 0) AS m, COUNT(*) AS n FROM nintendo_games WHERE user_id=?", (user_id,)
        )
        return int(row["m"]), int(row["n"])

    async def week_minutes(self, user_id: int) -> int:
        since = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%d")
        return await self.db.fetchval(
            "SELECT COALESCE(SUM(minutes), 0) FROM nintendo_daily WHERE user_id=? AND day >= ?", (user_id, since), 0
        )

    async def leaderboard(self, user_ids: list[int], period: str = "all", title_id: str | None = None, limit: int = 10):
        """Rank public, linked users among ``user_ids``. period: all | week | month."""
        if not user_ids:
            return []
        marks = ",".join("?" * len(user_ids))
        params: list = list(user_ids)
        if period == "all":
            sql = (
                f"SELECT g.user_id, SUM(g.total_minutes) AS minutes FROM nintendo_games g "
                f"JOIN nintendo_accounts a ON a.user_id = g.user_id AND a.public = 1 WHERE g.user_id IN ({marks})"
            )
            if title_id:
                sql += " AND g.title_id = ?"
                params.append(title_id)
        else:
            days = 7 if period == "week" else 30
            since = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d")
            sql = (
                f"SELECT d.user_id, SUM(d.minutes) AS minutes FROM nintendo_daily d "
                f"JOIN nintendo_accounts a ON a.user_id = d.user_id AND a.public = 1 WHERE d.user_id IN ({marks}) AND d.day >= ?"
            )
            params.append(since)
            if title_id:
                sql += " AND d.title_id = ?"
                params.append(title_id)
        sql += " GROUP BY 1 HAVING minutes > 0 ORDER BY minutes DESC LIMIT ?"
        params.append(limit)
        return await self.db.fetchall(sql, tuple(params))

    async def popular_games(self, user_ids: list[int], days: int = 7, limit: int = 10):
        if not user_ids:
            return []
        marks = ",".join("?" * len(user_ids))
        since = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d")
        return await self.db.fetchall(
            f"SELECT d.title_id, MAX(g.title_name) AS title_name, SUM(d.minutes) AS minutes, COUNT(DISTINCT d.user_id) AS players "
            f"FROM nintendo_daily d JOIN nintendo_accounts a ON a.user_id = d.user_id AND a.public = 1 "
            f"LEFT JOIN nintendo_games g ON g.user_id = d.user_id AND g.title_id = d.title_id "
            f"WHERE d.user_id IN ({marks}) AND d.day >= ? GROUP BY d.title_id ORDER BY players DESC, minutes DESC LIMIT ?",
            (*user_ids, since, limit),
        )

    async def players_of(self, user_ids: list[int], title_id: str):
        if not user_ids:
            return []
        marks = ",".join("?" * len(user_ids))
        return await self.db.fetchall(
            f"SELECT g.user_id, g.total_minutes, g.last_played FROM nintendo_games g "
            f"JOIN nintendo_accounts a ON a.user_id = g.user_id AND a.public = 1 "
            f"WHERE g.user_id IN ({marks}) AND g.title_id = ? ORDER BY g.total_minutes DESC LIMIT 25",
            (*user_ids, title_id),
        )

    async def search_titles(self, user_ids: list[int], query: str, limit: int = 25):
        if not user_ids:
            return []
        marks = ",".join("?" * len(user_ids))
        return await self.db.fetchall(
            f"SELECT title_id, MAX(title_name) AS title_name, COUNT(*) AS players FROM nintendo_games "
            f"WHERE user_id IN ({marks}) AND title_name LIKE ? GROUP BY title_id ORDER BY players DESC LIMIT ?",
            (*user_ids, f"%{query}%", limit),
        )

    # Badge ------------------------------------------------------------------------

    async def _cover(self, url: str) -> bytes | None:
        if not url:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".img")
        if path.exists():
            return path.read_bytes()
        try:
            resp = await self.http.get(url)
            if resp.status_code == 200 and resp.content:
                path.write_bytes(resp.content)
                return resp.content
        except httpx.HTTPError:
            pass
        return None

    async def badge(self, user_id: int, name: str, avatar: bytes | None, mode: str = "recent", count: int = 5) -> bytes:
        rows = await (self.top_games(user_id, count) if mode == "top" else self.recent_games(user_id, count))
        covers = await asyncio.gather(*(self._cover(r["image_url"]) for r in rows))
        games = [
            images.BadgeGame(r["title_name"], r["total_minutes"], format_day(r["last_played"]), cover)
            for r, cover in zip(rows, covers, strict=True)
        ]
        total_minutes, total_titles = await self.totals(user_id)
        subtitle = "Najczęściej grane" if mode == "top" else "Ostatnio grane"
        return await asyncio.to_thread(
            images.nintendo_badge, name, avatar, games, total_minutes, total_titles, subtitle
        )
