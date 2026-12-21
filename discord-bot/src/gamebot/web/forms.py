"""Generate HTML form fields from the pydantic config models and parse submitted forms back."""

import types
import typing
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

FIELD_LABELS: dict[str, str] = {
    "enabled": "Włączone",
    "admin_role": "Rola administratora (nazwa lub ID)",
    "moderator_role": "Rola moderatora (nazwa lub ID)",
    "warn_timeout_at": "Wyciszenie po tylu ostrzeżeniach",
    "warn_timeout_minutes": "Długość wyciszenia (minuty)",
    "warn_kick_at": "Wyrzucenie po tylu ostrzeżeniach",
    "warn_ban_at": "Ban po tylu ostrzeżeniach",
    "dm_on_punish": "Wysyłaj karanym wiadomość prywatną",
    "anti_spam": "Blokuj spam",
    "spam_messages": "Spam: maks. wiadomości",
    "spam_seconds": "Spam: w ciągu sekund",
    "block_invites": "Blokuj zaproszenia na inne serwery",
    "block_links": "Blokuj linki spoza listy",
    "allowed_domains": "Dozwolone domeny (jedna na linię)",
    "bad_words": "Zakazane słowa (jedno na linię)",
    "max_mentions": "Maks. oznaczeń w wiadomości",
    "caps_ratio": "Próg CAPS LOCK (0-1)",
    "caps_min_length": "CAPS: min. długość wiadomości",
    "exempt_role_ids": "Role zwolnione z automoda",
    "exempt_channel_ids": "Kanały bez automoda",
    "warn_on_violation": "Dawaj ostrzeżenie za naruszenie",
    "channel_id": "Kanał",
    "messages": "Wiadomości (usunięte/edytowane)",
    "members": "Wejścia, wyjścia, pseudonimy",
    "moderation": "Kary i automod",
    "voice": "Kanały głosowe",
    "roles": "Zmiany ról",
    "message": "Treść wiadomości",
    "goodbye_enabled": "Pożegnania włączone",
    "goodbye_channel_id": "Kanał pożegnań (puste = jak powitania)",
    "goodbye_message": "Treść pożegnania",
    "dm_message": "Wiadomość prywatna do nowej osoby (puste = brak)",
    "auto_role_ids": "Role nadawane na start",
    "role_id": "Rola",
    "mode": "Tryb (button / captcha)",
    "category_id": "Kategoria ticketów",
    "staff_role_ids": "Role ekipy",
    "transcript_channel_id": "Kanał na zapisy rozmów",
    "open_message": "Wiadomość powitalna w tickecie",
    "max_open_per_user": "Maks. otwartych ticketów na osobę",
    "xp_min": "XP za wiadomość (min)",
    "xp_max": "XP za wiadomość (max)",
    "cooldown_seconds": "Przerwa między nagrodami XP (s)",
    "voice_xp_per_minute": "XP za minutę na głosowym",
    "announce_channel_id": "Kanał ogłoszeń (puste = ten sam kanał)",
    "announce_message": "Treść ogłoszenia",
    "rewards": "Nagrody za poziomy",
    "stack_rewards": "Zostawiaj niższe role-nagrody",
    "no_xp_channel_ids": "Kanały bez XP",
    "currency": "Nazwa waluty",
    "currency_emoji": "Emoji waluty",
    "daily_amount": "Nagroda /daily",
    "work_min": "/praca: min",
    "work_max": "/praca: max",
    "work_cooldown_minutes": "/praca: przerwa (min)",
    "message_reward": "Monety za wiadomość",
    "shop": "Sklep",
    "dj_role_id": "Rola DJ (puste = każdy)",
    "max_queue": "Maks. długość kolejki",
    "default_volume": "Domyślna głośność (%)",
    "youtube": "Kanały YouTube",
    "twitch": "Kanały Twitch",
    "members_channel_id": "Kanał: liczba członków",
    "members_template": "Nazwa: członkowie",
    "online_channel_id": "Kanał: online",
    "online_template": "Nazwa: online",
    "boosts_channel_id": "Kanał: boosty",
    "boosts_template": "Nazwa: boosty",
    "youtube_channel_id": "Kanał: subskrypcje YT",
    "youtube_template": "Nazwa: subskrypcje",
    "youtube_source_channel": "ID kanału YouTube (UC…)",
    "reply_on_mention": "Odpowiadaj po oznaczeniu",
    "allowed_channel_ids": "Tylko na kanałach (puste = wszędzie)",
    "persona": "Osobowość bota",
    "daily_limit_per_user": "Dzienny limit pytań na osobę",
    "weekly_summary": "Cotygodniowe podsumowanie (poniedziałek)",
    "remind_minutes_before": "Przypomnienie przed startem (min)",
    "level": "Poziom",
    "name": "Nazwa",
    "price": "Cena",
    "description": "Opis",
    "discord_channel_id": "Kanał Discord",
    "ping_role_id": "Pinguj rolę",
    "login": "Login Twitch",
}

LONG_TEXT = {"message", "goodbye_message", "dm_message", "open_message", "persona", "announce_message"}

HELP: dict[str, str] = {
    "message": "Zmienne: {user} {name} {server} {count} (powiadomienia: {title} {url} {author} {game})",
    "goodbye_message": "Zmienne: {user} {name} {server} {count}",
    "announce_message": "Zmienne: {user} {name} {level}",
}


@dataclass
class FieldSpec:
    name: str
    label: str
    kind: str  # bool | int | float | str | text | channel | channels | role | roles | strlist | models
    value: Any
    help: str = ""
    children: list["FieldSpec"] = field(default_factory=list)  # for kind == models: template fields
    rows: list[list["FieldSpec"]] = field(default_factory=list)


def _unwrap(annotation: Any) -> Any:
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


def _kind(name: str, annotation: Any) -> str:
    ann = _unwrap(annotation)
    if typing.get_origin(ann) is list:
        (inner,) = typing.get_args(ann)
        if isinstance(inner, type) and issubclass(inner, BaseModel):
            return "models"
        if inner is int:
            return "roles" if name.endswith("role_ids") else "channels"
        return "strlist"
    if ann is bool:
        return "bool"
    if ann is int:
        if name.endswith("channel_id") or name == "category_id":
            return "channel"
        if name.endswith("role_id"):
            return "role"
        return "int"
    if ann is float:
        return "float"
    return "text" if name in LONG_TEXT else "str"


def describe(model: BaseModel) -> list[FieldSpec]:
    specs = []
    for name, info in type(model).model_fields.items():
        kind = _kind(name, info.annotation)
        value = getattr(model, name)
        spec = FieldSpec(
            name, FIELD_LABELS.get(name, name.replace("_", " ").capitalize()), kind, value, HELP.get(name, "")
        )
        if kind == "models":
            (item_cls,) = typing.get_args(_unwrap(info.annotation))
            spec.children = [
                FieldSpec(n, FIELD_LABELS.get(n, n), _kind(n, i.annotation), None)
                for n, i in item_cls.model_fields.items()
            ]
            spec.rows = [describe(item) for item in value]
        specs.append(spec)
    return specs


def _to_value(kind: str, raw: str | None, values: list[str]) -> Any:
    if kind == "bool":
        return raw in ("on", "true", "1")
    if kind in ("channel", "role"):
        return int(raw) if raw else None
    if kind in ("channels", "roles"):
        return [int(v) for v in values if v]
    if kind == "strlist":
        return [line.strip() for line in (raw or "").splitlines() if line.strip()]
    if kind == "int":
        return int(raw) if raw not in (None, "") else None
    if kind == "float":
        return float(raw.replace(",", ".")) if raw not in (None, "") else None
    return raw if raw is not None else ""


def parse(model_cls: type[BaseModel], form: Any, prefix: str = "") -> dict:
    """Turn submitted form data (a starlette FormData / multidict) into a dict for ``model_cls``."""
    data: dict[str, Any] = {}
    for name, info in model_cls.model_fields.items():
        key = prefix + name
        kind = _kind(name, info.annotation)
        if kind == "models":
            (item_cls,) = typing.get_args(_unwrap(info.annotation))
            count = int(form.get(f"{key}.__count", 0) or 0)
            items = []
            for i in range(count):
                row_prefix = f"{key}.{i}."
                if form.get(row_prefix + "__delete"):
                    continue
                row = parse(item_cls, form, row_prefix)
                required = [n for n, f in item_cls.model_fields.items() if f.is_required()]
                if all(row.get(n) not in (None, "") for n in required):
                    items.append(row)
            data[name] = items
            continue
        raw = form.get(key)
        value = _to_value(kind, raw, form.getlist(key) if hasattr(form, "getlist") else [])
        if value is None and kind in ("int", "float") and not info.is_required():
            value = info.get_default(call_default_factory=True)
        data[name] = value
    return data
