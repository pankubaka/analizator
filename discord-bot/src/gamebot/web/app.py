"""Web panel: Discord OAuth2 login, per-guild settings, stats and public Nintendo badges."""

import logging
import secrets
from pathlib import Path
from urllib.parse import urlencode

import discord
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.middleware.sessions import SessionMiddleware

from gamebot.bot import GameBot, member_is_admin
from gamebot.config import Settings
from gamebot.db import Database
from gamebot.guild_config import SECTION_LABELS, GuildConfig
from gamebot.utils import format_minutes, level_from_xp
from gamebot.web.forms import describe, parse

log = logging.getLogger(__name__)
DISCORD_API = "https://discord.com/api/v10"
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# Permissions requested in the invite link: administrator keeps setup simple for a single-owner server.
INVITE_PERMISSIONS = 8


def create_app(settings: Settings, db: Database, bot: GameBot) -> FastAPI:
    app = FastAPI(title="Panel bota", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="gamebot_session",
        same_site="lax",
        https_only=settings.public_url.startswith("https://"),
        max_age=7 * 86400,
    )
    redirect_uri = f"{settings.public_url.rstrip('/')}/callback"

    def render(request: Request, template: str, status_code: int = 200, **ctx) -> HTMLResponse:
        if "csrf" not in request.session:
            request.session["csrf"] = secrets.token_urlsafe(24)
        ctx.update(
            request=request,
            user=request.session.get("user"),
            csrf=request.session["csrf"],
            bot_name=bot.user.name if bot.user else "Bot",
            flash=request.session.pop("flash", None),
        )
        return TEMPLATES.TemplateResponse(request, template, ctx, status_code=status_code)

    def invite_url(guild_id: int | None = None) -> str:
        params = {
            "client_id": settings.discord_client_id,
            "permissions": INVITE_PERMISSIONS,
            "scope": "bot applications.commands",
        }
        if guild_id:
            params["guild_id"] = guild_id
        return f"https://discord.com/oauth2/authorize?{urlencode(params)}"

    async def require_admin(request: Request, guild_id: int) -> discord.Guild:
        user = request.session.get("user")
        if not user:
            raise HTTPException(status_code=401)
        guild = bot.get_guild(guild_id)
        if guild is None:
            raise HTTPException(status_code=404, detail="Bot nie jest na tym serwerze")
        member = guild.get_member(int(user["id"]))
        if member is None:
            try:
                member = await guild.fetch_member(int(user["id"]))
            except discord.HTTPException as exc:
                raise HTTPException(status_code=403) from exc
        if not await member_is_admin(bot, member):
            raise HTTPException(status_code=403, detail="Brak uprawnień administratora")
        return guild

    @app.exception_handler(401)
    async def unauthorized(request: Request, exc: HTTPException):
        request.session["next"] = str(request.url.path)
        return RedirectResponse("/login")

    @app.exception_handler(403)
    async def forbidden(request: Request, exc: HTTPException):
        return render(request, "error.html", 403, message=exc.detail or "Brak dostępu.")

    @app.exception_handler(404)
    async def not_found(request: Request, exc: HTTPException):
        return render(
            request, "error.html", 404, message=exc.detail if exc.detail != "Not Found" else "Nie znaleziono."
        )

    # Auth ---------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        if request.session.get("user"):
            return RedirectResponse("/dashboard")
        return render(request, "index.html", invite=invite_url())

    @app.get("/login")
    async def login(request: Request):
        if not settings.discord_client_id or not settings.discord_client_secret:
            return render(request, "error.html", message="Brak DISCORD_CLIENT_ID / DISCORD_CLIENT_SECRET w .env.")
        state = secrets.token_urlsafe(24)
        request.session["oauth_state"] = state
        params = {
            "client_id": settings.discord_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "identify guilds",
            "state": state,
            "prompt": "none",
        }
        return RedirectResponse(f"https://discord.com/oauth2/authorize?{urlencode(params)}")

    @app.get("/callback")
    async def callback(request: Request, code: str = "", state: str = ""):
        if not code or state != request.session.pop("oauth_state", None):
            return render(request, "error.html", message="Logowanie nie powiodło się, spróbuj ponownie.")
        async with httpx.AsyncClient(timeout=15) as client:
            token_resp = await client.post(
                f"{DISCORD_API}/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                auth=(settings.discord_client_id, settings.discord_client_secret),
            )
            if token_resp.status_code != 200:
                log.warning("OAuth token exchange failed: %s", token_resp.text[:200])
                return render(request, "error.html", message="Discord odrzucił logowanie.")
            access = token_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {access}"}
            me = (await client.get(f"{DISCORD_API}/users/@me", headers=headers)).json()
            guilds = (await client.get(f"{DISCORD_API}/users/@me/guilds", headers=headers)).json()
        request.session["user"] = {
            "id": me["id"],
            "name": me.get("global_name") or me["username"],
            "avatar": f"https://cdn.discordapp.com/avatars/{me['id']}/{me['avatar']}.png?size=64"
            if me.get("avatar")
            else None,
        }
        # Guilds where the user can manage the server (used to offer the invite link).
        request.session["manageable"] = [
            {"id": g["id"], "name": g["name"]}
            for g in guilds
            if g.get("owner") or (int(g.get("permissions", 0)) & 0x28)  # ADMINISTRATOR | MANAGE_GUILD
        ][:100]
        return RedirectResponse(request.session.pop("next", "/dashboard"))

    @app.get("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/")

    # Dashboard ----------------------------------------------------------------------

    @app.get("/dashboard", response_class=HTMLResponse)
    async def dashboard(request: Request):
        user = request.session.get("user")
        if not user:
            return RedirectResponse("/login")
        uid = int(user["id"])
        mine = []
        for guild in bot.guilds:
            member = guild.get_member(uid)
            if member and await member_is_admin(bot, member):
                mine.append(guild)
        present = {str(g.id) for g in bot.guilds}
        invitable = [g for g in request.session.get("manageable", []) if g["id"] not in present]
        return render(
            request,
            "dashboard.html",
            guilds=mine,
            invitable=[{**g, "invite": invite_url(int(g["id"]))} for g in invitable],
        )

    @app.get("/guild/{guild_id}", response_class=HTMLResponse)
    async def guild_overview(request: Request, guild_id: int):
        guild = await require_admin(request, guild_id)
        top = await db.fetchall(
            "SELECT user_id, xp FROM levels WHERE guild_id=? ORDER BY xp DESC LIMIT 10", (guild_id,)
        )
        cases = await db.fetchall("SELECT * FROM mod_cases WHERE guild_id=? ORDER BY id DESC LIMIT 10", (guild_id,))
        tickets = await db.fetchval("SELECT COUNT(*) FROM tickets WHERE guild_id=? AND status='open'", (guild_id,), 0)
        ids = [m.id for m in guild.members]
        nintendo = await bot.nintendo.leaderboard(ids, "week", limit=10)
        popular = await bot.nintendo.popular_games(ids, 7, 10)

        def name(uid: int) -> str:
            member = guild.get_member(uid)
            return member.display_name if member else str(uid)

        return render(
            request,
            "overview.html",
            guild=guild,
            sections=SECTION_LABELS,
            top=[{"name": name(r["user_id"]), "xp": r["xp"], "level": level_from_xp(r["xp"])[0]} for r in top],
            cases=[{**dict(r), "user": name(r["user_id"]), "mod": name(r["moderator_id"])} for r in cases],
            tickets=tickets,
            nintendo=[
                {"name": name(r["user_id"]), "time": format_minutes(r["minutes"]), "id": r["user_id"]} for r in nintendo
            ],
            popular=[{**dict(r), "time": format_minutes(r["minutes"])} for r in popular],
            public_url=settings.public_url,
        )

    @app.get("/guild/{guild_id}/{section}", response_class=HTMLResponse)
    async def edit_section(request: Request, guild_id: int, section: str):
        guild = await require_admin(request, guild_id)
        if section not in SECTION_LABELS:
            raise HTTPException(status_code=404)
        config = await db.get_config(guild_id)
        channels = [
            (
                c.id,
                (
                    "📁 "
                    if isinstance(c, discord.CategoryChannel)
                    else "🔊 "
                    if isinstance(c, discord.VoiceChannel)
                    else "# "
                )
                + c.name,
            )
            for c in sorted(
                guild.channels, key=lambda c: (c.category.position if c.category else c.position, c.position)
            )
            if not isinstance(c, discord.StageChannel | discord.ForumChannel)
        ]
        roles = [(r.id, r.name) for r in reversed(guild.roles) if not r.is_default() and not r.managed]
        return render(
            request,
            "section.html",
            guild=guild,
            section=section,
            sections=SECTION_LABELS,
            fields=describe(getattr(config, section)),
            channels=channels,
            roles=roles,
        )

    @app.post("/guild/{guild_id}/{section}")
    async def save_section(request: Request, guild_id: int, section: str):
        await require_admin(request, guild_id)
        if section not in SECTION_LABELS:
            raise HTTPException(status_code=404)
        form = await request.form()
        if form.get("csrf") != request.session.get("csrf"):
            raise HTTPException(status_code=403, detail="Sesja wygasła, odśwież stronę.")
        config = await db.get_config(guild_id)
        section_cls = type(getattr(config, section))
        try:
            data = config.model_dump()
            data[section] = parse(section_cls, form)
            await db.save_config(guild_id, GuildConfig.model_validate(data))
            request.session["flash"] = ("ok", "Zapisano zmiany.")
        except (ValidationError, ValueError) as exc:
            request.session["flash"] = ("err", f"Nie zapisano: {exc}")
        return RedirectResponse(f"/guild/{guild_id}/{section}", status_code=303)

    # Public badge -------------------------------------------------------------------

    @app.get("/badge/nintendo/{user_id}.png")
    async def nintendo_badge(user_id: int, tryb: str = "recent", ile: int = 5):
        account = await bot.nintendo.account(user_id)
        if account is None or not account["public"]:
            raise HTTPException(status_code=404)
        user = bot.get_user(user_id)
        if user is None:
            try:
                user = await bot.fetch_user(user_id)
            except discord.HTTPException as exc:
                raise HTTPException(status_code=404) from exc
        avatar = await user.display_avatar.replace(size=256, format="png").read()
        png = await bot.nintendo.badge(
            user_id, user.display_name, avatar, "top" if tryb == "top" else "recent", max(1, min(ile, 8))
        )
        return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=1800"})

    @app.get("/health")
    async def health():
        return {"ok": True, "discord": bot.is_ready()}

    return app
