"""Turning user-typed text into typed config values (used by slash commands and the panel)."""

import re
import types
import typing
from typing import Any

from pydantic import BaseModel

from gamebot.guild_config import GuildConfig

_TRUE = {"tak", "t", "true", "1", "on", "wł", "wl", "włącz", "wlacz", "yes", "y"}
_FALSE = {"nie", "n", "false", "0", "off", "wył", "wyl", "wyłącz", "wylacz", "no"}
_ID_RE = re.compile(r"\d{15,21}")


class ConfigValueError(ValueError):
    pass


def _unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0], True
    return annotation, False


def editable_fields(section: BaseModel) -> dict[str, Any]:
    """Scalar and list-of-scalar fields that can be edited as text."""
    result = {}
    for name, field in type(section).model_fields.items():
        annotation, _ = _unwrap_optional(field.annotation)
        if annotation in (bool, int, float, str):
            result[name] = field.annotation
        elif typing.get_origin(annotation) is list:
            (inner,) = typing.get_args(annotation)
            if inner in (int, str):
                result[name] = field.annotation
    return result


def _parse_id(text: str) -> int:
    match = _ID_RE.search(text)
    if not match:
        raise ConfigValueError(f"'{text}' nie wygląda na kanał, rolę ani ID")
    return int(match.group(0))


def coerce(annotation: Any, raw: str) -> Any:
    annotation, optional = _unwrap_optional(annotation)
    text = raw.strip()
    if optional and text.lower() in {"", "brak", "none", "-", "usuń", "usun"}:
        return None
    if annotation is bool:
        low = text.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ConfigValueError("Podaj tak/nie")
    if annotation is int:
        if text.lstrip("-").isdigit() and len(text.lstrip("-")) < 15:
            return int(text)
        return _parse_id(text)
    if annotation is float:
        try:
            return float(text.replace(",", "."))
        except ValueError as exc:
            raise ConfigValueError("Podaj liczbę, np. 0.8") from exc
    if annotation is str:
        return raw.replace("\\n", "\n")
    if typing.get_origin(annotation) is list:
        (inner,) = typing.get_args(annotation)
        if text.lower() in {"", "brak", "-"}:
            return []
        if inner is int:
            return [int(m) for m in _ID_RE.findall(text)]
        return [item.strip() for item in re.split(r"[,\n]", text) if item.strip()]
    raise ConfigValueError("Tego pola nie da się ustawić tekstem, użyj panelu WWW")


def set_value(config: GuildConfig, section: str, field: str, raw: str) -> GuildConfig:
    if section not in GuildConfig.model_fields:
        raise ConfigValueError(f"Nie ma sekcji '{section}'")
    section_model = getattr(config, section)
    fields = editable_fields(section_model)
    if field not in fields:
        raise ConfigValueError(f"Nie ma pola '{field}' w sekcji '{section}'")
    data = config.model_dump()
    data[section][field] = coerce(fields[field], raw)
    return GuildConfig.model_validate(data)


def display_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "tak" if value else "nie"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "—"
    return str(value)
