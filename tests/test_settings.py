import copy

import pytest
from builders import SPEC_VALUES

from tradeguide.settings import DEFAULT_SETTINGS_PATH, SettingsError, load_settings, settings_from_dict


def changed(section, key, value):
    raw = copy.deepcopy(SPEC_VALUES)
    raw[section][key] = value
    return raw


def test_project_settings_file_loads_with_every_key():
    settings = load_settings(DEFAULT_SETTINGS_PATH)
    for section, values in SPEC_VALUES.items():
        assert set(vars(getattr(settings, section))) == set(values)


def test_spec_values_load(settings):
    assert settings.risk.risk_per_trade == 500
    assert settings.risk.daily_loss_limit == 1000
    assert settings.risk.total_loss_stop == 2000
    assert settings.risk.money_per_trade == 5000
    assert settings.entry.max_above_trigger_pct == 0.4
    assert settings.levels.lookback_days == 40


def test_unknown_key_is_an_error():
    raw = copy.deepcopy(SPEC_VALUES)
    raw["risk"]["risk_per_trad"] = 500
    with pytest.raises(SettingsError, match="unknown keys: risk_per_trad"):
        settings_from_dict(raw)


def test_missing_key_is_an_error():
    raw = copy.deepcopy(SPEC_VALUES)
    del raw["entry"]["valid_days"]
    with pytest.raises(SettingsError, match="missing keys: valid_days"):
        settings_from_dict(raw)


def test_missing_section_is_an_error():
    raw = copy.deepcopy(SPEC_VALUES)
    del raw["hammer"]
    with pytest.raises(SettingsError, match="missing keys: hammer"):
        settings_from_dict(raw)


@pytest.mark.parametrize(
    "section, key, value",
    [
        ("levels", "lookback_days", "40"),
        ("levels", "lookback_days", 40.5),
        ("levels", "lookback_days", True),
        ("breakout", "enabled", 1),
        ("risk", "risk_per_trade", "500"),
    ],
)
def test_wrong_type_is_an_error(section, key, value):
    with pytest.raises(SettingsError, match="must be"):
        settings_from_dict(changed(section, key, value))


@pytest.mark.parametrize(
    "section, key, value",
    [
        ("risk", "risk_per_trade", 0),
        ("risk", "money_per_trade", -1),
        ("levels", "min_touches", 1),
        ("breakout", "rsi_max", 101),
        ("data", "mode", "paper"),
    ],
)
def test_impossible_value_is_an_error(section, key, value):
    with pytest.raises(SettingsError):
        settings_from_dict(changed(section, key, value))
