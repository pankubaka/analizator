import pytest

from gamebot.config_edit import ConfigValueError, coerce, editable_fields, set_value
from gamebot.guild_config import GuildConfig, WelcomeConfig


def test_coerce_types():
    assert coerce(bool, "tak") is True
    assert coerce(bool, "Wyłącz") is False
    assert coerce(int, "15") == 15
    assert coerce(int | None, "<#123456789012345678>") == 123456789012345678
    assert coerce(int | None, "brak") is None
    assert coerce(float, "0,75") == 0.75
    assert coerce(list[int], "<@&111111111111111111> <@&222222222222222222>") == [
        111111111111111111,
        222222222222222222,
    ]
    assert coerce(list[str], "a, b ,c") == ["a", "b", "c"]
    assert coerce(str, "linia\\ndruga") == "linia\ndruga"
    with pytest.raises(ConfigValueError):
        coerce(bool, "może")


def test_set_value():
    config = set_value(GuildConfig(), "welcome", "channel_id", "<#123456789012345678>")
    assert config.welcome.channel_id == 123456789012345678
    with pytest.raises(ConfigValueError):
        set_value(GuildConfig(), "welcome", "nope", "x")
    with pytest.raises(ConfigValueError):
        set_value(GuildConfig(), "nope", "x", "x")


def test_editable_fields_skip_nested_models():
    fields = editable_fields(WelcomeConfig())
    assert "auto_role_ids" in fields and "message" in fields
    assert "rewards" not in editable_fields(GuildConfig().levels)
