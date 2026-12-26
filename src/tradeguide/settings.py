"""Load the rule and risk settings from config/settings.toml.

Every number the rules use lives in that file so the backtest can judge it.
A missing or unknown key is an error: a typo must never fall back to a default.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields
from datetime import date, datetime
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
    history_start: date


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
    money_per_trade_is_placeholder: bool


@dataclass(frozen=True)
class CostSettings:
    brokerage_pct: float
    brokerage_max: float
    brokerage_min: float
    stt_pct: float
    exchange_pct: float
    sebi_per_crore: float
    ipft_pct: float
    stamp_duty_buy_pct: float
    gst_pct: float
    dp_charge_per_sell: float
    slippage_pct: float


@dataclass(frozen=True)
class BacktestSettings:
    start: date
    holdout_start: date
    min_trades: int
    max_drawdown_pct: float  # worst fall allowed, as % of the most money in trades at once
    max_drawdown_vs_index: bool  # instead: no worse than the index fund's worst fall


@dataclass(frozen=True)
class TaxSettings:
    stcg_pct: float
    ltcg_pct: float
    ltcg_exemption: float
    cess_pct: float
    loss_carry_years: int


@dataclass(frozen=True)
class BenchmarkSettings:
    index_fund_expense_pct: float
    trend_filter_days: int


@dataclass(frozen=True)
class SituationSettings:
    enabled: bool
    intraday_start: date
    results_block_days: int
    rbi_block_days: int
    market_average_days: int
    swing_side_candles: int
    ema_fast_days: int
    sma_mid_days: int
    sma_slow_days: int
    weekly_average_weeks: int
    adx_days: int
    adx_uptrend_min: float
    adx_range_max: float
    rsi_days: int
    volume_average_days: int
    breakout_volume_ratio: float
    breakout_rsi_min: float
    breakout_rsi_max: float
    macd_fast_days: int
    macd_slow_days: int
    macd_signal_days: int
    bollinger_days: int
    bollinger_std: float
    squeeze_percentile: float
    squeeze_window_days: int
    squeeze_recent_days: int
    retrace_min_pct: float
    retrace_max_pct: float
    level_tolerance_pct: float
    pullback_rsi_min: float
    pullback_rsi_max: float
    range_rsi_max: float
    doji_body_max_pct: float
    shooting_star_upper_to_body: float
    shooting_star_lower_to_body: float
    bearish_block_days: int
    double_top_days: int
    atr_days: int
    atr_stop_multiple: float
    min_reward_risk: float
    round_number_step: float
    round_number_zone_pct: float
    hour_swing_side_candles: int
    max_spread_pct: float


@dataclass(frozen=True)
class RevisionSettings:
    charges_filter: bool
    max_charges_to_risk_pct: float
    longer_target: bool
    target_risk_multiple: float
    max_holding_days: int


@dataclass(frozen=True)
class MomentumSettings:
    capital: float
    holdings: int
    exit_rank: int
    lookback_days: int
    skip_days: int
    market_average_days: int
    vol_target_pct: float
    vol_days: int
    max_invested_pct: float
    rebalance_band_pct: float
    high_days: int
    pause_fall_pct: float
    capital_is_placeholder: bool
    min_monthly_returns: int
    min_completed_trades: int


@dataclass(frozen=True)
class InvestSettings:
    emergency_months: int  # emergency fund target: this many months of expenses
    trading_cap_pct: float  # money in trades at most this % of everything invested


@dataclass(frozen=True)
class GuardSettings:
    loss_streak_pause: int  # pause after this many losing trades in a row
    review_wait_days: int  # a review lifts a pause from this many trading days after the last sale
    max_charges_to_risk_pct: float  # a trade idea fails when charges exceed this % of its loss at the stop
    min_review_note_chars: int


@dataclass(frozen=True)
class Settings:
    data: DataSettings
    levels: LevelSettings
    breakout: BreakoutSettings
    hammer: HammerSettings
    entry: EntrySettings
    exit: ExitSettings
    risk: RiskSettings
    costs: CostSettings
    backtest: BacktestSettings
    tax: TaxSettings
    benchmark: BenchmarkSettings
    situation: SituationSettings
    revision: RevisionSettings
    momentum: MomentumSettings
    invest: InvestSettings
    guard: GuardSettings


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
    elif kind is date:
        ok = isinstance(value, date) and not isinstance(value, datetime)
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
    if not settings.data.history_start < settings.backtest.start < settings.backtest.holdout_start:
        raise SettingsError("dates must run data.history_start < backtest.start < backtest.holdout_start")
