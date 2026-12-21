"""Image cards rendered with Pillow: welcome, rank and Nintendo badge."""

import io
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from gamebot.utils import format_minutes

FONT_DIRS = [
    Path(__file__).parent / "assets",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
]
RED = (230, 0, 18)
BG = (24, 25, 30)
CARD = (36, 38, 46)
TEXT = (240, 240, 245)
MUTED = (160, 163, 175)
PLACEHOLDER = (90, 92, 104)


@lru_cache(maxsize=32)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = ["DejaVuSans-Bold.ttf", "Arial Bold.ttf"] if bold else ["DejaVuSans.ttf", "Arial.ttf"]
    for directory in FONT_DIRS:
        for name in names:
            path = directory / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _circle(data: bytes | None, size: int) -> Image.Image:
    if data:
        try:
            img = Image.open(io.BytesIO(data)).convert("RGBA")
        except OSError:
            img = Image.new("RGBA", (size, size), PLACEHOLDER)
    else:
        img = Image.new("RGBA", (size, size), PLACEHOLDER)
    img = ImageOps.fit(img, (size, size))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    img.putalpha(mask)
    return img


def _fit(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: int) -> str:
    if draw.textlength(text, font=fnt) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=fnt) > max_width:
        text = text[:-1]
    return text + "…"


def welcome_card(name: str, server: str, count: int, avatar: bytes | None) -> bytes:
    w, h = 1000, 360
    img = Image.new("RGB", (w, h), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, w, 10), fill=RED)
    av = _circle(avatar, 200)
    img.paste(av, (60, 80), av)
    draw.ellipse((54, 74, 266, 286), outline=RED, width=6)
    draw.text((310, 95), "WITAJ!", font=font(34, True), fill=RED)
    draw.text((310, 140), _fit(draw, name, font(58, True), 640), font=font(58, True), fill=TEXT)
    draw.text((310, 225), _fit(draw, f"na serwerze {server}", font(30), 640), font=font(30), fill=MUTED)
    draw.text((310, 268), f"Członek #{count}", font=font(26), fill=MUTED)
    return _png(img)


def rank_card(
    name: str, avatar: bytes | None, level: int, xp_in: int, xp_needed: int, rank: int, total_xp: int
) -> bytes:
    w, h = 1000, 300
    img = Image.new("RGB", (w, h), BG)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((20, 20, w - 20, h - 20), radius=28, fill=CARD)
    av = _circle(avatar, 190)
    img.paste(av, (50, 55), av)
    draw.text((280, 60), _fit(draw, name, font(46, True), 450), font=font(46, True), fill=TEXT)
    draw.text((w - 60, 62), f"#{rank}", font=font(46, True), fill=RED, anchor="ra")
    draw.text((280, 125), f"Poziom {level}", font=font(32, True), fill=RED)
    draw.text((w - 60, 132), f"{xp_in} / {xp_needed} XP", font=font(26), fill=MUTED, anchor="ra")
    bar = (280, 185, w - 60, 225)
    draw.rounded_rectangle(bar, radius=20, fill=(60, 62, 72))
    frac = 0 if xp_needed <= 0 else max(0.0, min(1.0, xp_in / xp_needed))
    if frac > 0:
        draw.rounded_rectangle(
            (bar[0], bar[1], bar[0] + max(40, int((bar[2] - bar[0]) * frac)), bar[3]), radius=20, fill=RED
        )
    draw.text((280, 240), f"Łącznie {total_xp} XP", font=font(20), fill=MUTED)
    return _png(img)


@dataclass
class BadgeGame:
    title: str
    minutes: int
    last_played: str  # already formatted
    cover: bytes | None = None


def nintendo_badge(
    name: str,
    avatar: bytes | None,
    games: list[BadgeGame],
    total_minutes: int,
    total_titles: int,
    subtitle: str = "Ostatnio grane",
) -> bytes:
    """Badge with the most recently played titles."""
    rows = max(1, len(games))
    row_h = 110
    w, h = 900, 175 + rows * row_h + 10
    img = Image.new("RGB", (w, h), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, w, 150), fill=RED)
    av = _circle(avatar, 110)
    img.paste(av, (30, 20), av)
    draw.ellipse((27, 17, 143, 133), outline=(255, 255, 255), width=4)
    draw.text((165, 28), _fit(draw, name, font(40, True), 700), font=font(40, True), fill=(255, 255, 255))
    draw.text(
        (165, 85),
        f"{subtitle}  •  {total_titles} gier  •  {format_minutes(total_minutes)} łącznie",
        font=font(22),
        fill=(255, 230, 230),
    )
    y = 175
    if not games:
        draw.text((40, y + 30), "Brak danych o grach. Użyj /nintendo odswiez.", font=font(24), fill=MUTED)
    for game in games:
        draw.rounded_rectangle((25, y, w - 25, y + row_h - 12), radius=18, fill=CARD)
        cover_size = row_h - 30
        if game.cover:
            try:
                cover = ImageOps.fit(Image.open(io.BytesIO(game.cover)).convert("RGB"), (cover_size, cover_size))
                mask = Image.new("L", (cover_size, cover_size), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, cover_size, cover_size), radius=12, fill=255)
                img.paste(cover, (40, y + 9), mask)
            except OSError:
                draw.rounded_rectangle((40, y + 9, 40 + cover_size, y + 9 + cover_size), radius=12, fill=RED)
        else:
            draw.rounded_rectangle((40, y + 9, 40 + cover_size, y + 9 + cover_size), radius=12, fill=RED)
            draw.text(
                (40 + cover_size / 2, y + 9 + cover_size / 2),
                game.title[:1],
                font=font(40, True),
                fill=(255, 255, 255),
                anchor="mm",
            )
        x = 40 + cover_size + 22
        draw.text((x, y + 16), _fit(draw, game.title, font(28, True), w - x - 60), font=font(28, True), fill=TEXT)
        draw.text(
            (x, y + 56), f"{format_minutes(game.minutes)}  •  ostatnio {game.last_played}", font=font(21), fill=MUTED
        )
        y += row_h
    return _png(img)
