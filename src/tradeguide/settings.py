"""Load the rule and risk settings from config/settings.toml.

Every number the rules use lives in that file so the backtest can judge it.
A missing or unknown key is an error: a typo must never fall back to a default.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Iterable, get_type_hints

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.toml"


class SettingsError(ValueError):
    """The settings file is missing a value, has an unknown one, or has a wrong type."""


@dataclass(frozen=True)
class DataSettings:
    mode: str
    default_tick_size: float


@dataclass(frozen=True)
class LevelSettings:
    lookback_days: int
    min_touches: int
    touch_tolerance_pct: float


@dataclass(frozen=True)
class BreakoutSettings:
    enabled: bool
    min_volume_ratio: float
    volume_average_days: int
    rsi_period: int
    rsi_max: float
    trend_average_days: int
    stop_below_resistance_pct: float
    cancel_if_stop_hit_first: bool


@dataclass(frozen=True)
class HammerSettings:
    enabled: bool
    min_lower_wick_to_body: float
    max_upper_wick_to_body: float
    max_distance_from_support_pct: float
    stop_below_low_pct: float
    cancel_if_stop_hit_first: bool


@dataclass(frozen=True)
class EntrySettings:
    max_above_trigger_pct: float
    valid_days: int


@dataclass(frozen=True)
class ExitSettings:
    target_risk_multiple: float
    max_holding_days: int


@dataclass(frozen=True)
class RiskSettings:
    risk_per_trade: float
    daily_loss_limit: float
    total_loss_stop: float
    money_per_trade: float


@dataclass(frozen=True)
class Settings:
    data: DataSettings
    levels: LevelSettings
    breakout: BreakoutSettings
    hammer: HammerSettings
    entry: EntrySettings
    exit: ExitSettings
    risk: RiskSettings


_SECTIONS = {f.name: get_type_hints(Settings)[f.name] for f in fields(Settings)}


def load_settings(path: Path | str = DEFAULT_SETTINGS_PATH) -> Settings:
    with open(path, "rb") as f:
        return settings_from_dict(tomllib.load(f))


def settings_from_dict(raw: dict[str, Any]) -> Settings:
    _check_keys("settings", raw, _SECTIONS)
    settings = Settings(**{name: _build_section(name, raw[name], cls) for name, cls in _SECTIONS.items()})
    _validate(settings)
    return settings


def _check_keys(where: str, given: dict, wanted: Iterable[str]) -> None:
    wanted = set(wanted)
    unknown = sorted(set(given) - wanted)
    missing = sorted(wanted - set(given))
    if unknown:
        raise SettingsError(f"{where} has unknown keys: {', '.join(unknown)}")
    if missing:
        raise SettingsError(f"{where} is missing keys: {', '.join(missing)}")


def _build_section(name: str, values: Any, cls: type) -> Any:
    if not isinstance(values, dict):
        raise SettingsError(f"[{name}] must be a table")
    hints = get_type_hints(cls)
    _check_keys(f"[{name}]", values, hints)
    return cls(**{key: _typed(f"{name}.{key}", values[key], kind) for key, kind in hints.items()})


def _typed(where: str, value: Any, kind: type) -> Any:
    if kind is bool:
        ok = isinstance(value, bool)
    elif kind is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif kind is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        value = float(value) if ok else value
    else:
        ok = isinstance(value, kind)
    if not ok:
        raise SettingsError(f"{where} must be {kind.__name__}, got {value!r}")
    return value


def _validate(settings: Settings) -> None:
    if settings.data.mode not in ("sample", "live"):
        raise SettingsError('data.mode must be "sample" or "live"')
    for section in fields(settings):
        group = getattr(settings, section.name)
        for item in fields(group):
            value = getattr(group, item.name)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value <= 0:
                raise SettingsError(f"{section.name}.{item.name} must be above 0")
    if settings.levels.min_touches < 2:
        raise SettingsError("levels.min_touches must be at least 2")
    if settings.breakout.rsi_max > 100:
        raise SettingsError("breakout.rsi_max must be at most 100")
