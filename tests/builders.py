"""Hand-built candles and settings for tests. All prices are made up."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from tradeguide.candles import validate
from tradeguide.levels import Level
from tradeguide.patterns import Signal

BASE_VOLUME = 100_000

# The build spec's starting values, with ₹5,000 money per trade, pinned here so
# that editing config/settings.toml never changes what a test expects.
SPEC_VALUES = {
    "data": {"mode": "sample", "default_tick_size": 0.05, "history_start": date(2011, 1, 1)},
    "levels": {"lookback_days": 40, "min_touches": 2, "touch_tolerance_pct": 1.0},
    "breakout": {
        "enabled": True,
        "min_volume_ratio": 1.5,
        "volume_average_days": 20,
        "rsi_period": 14,
        "rsi_max": 70,
        "trend_average_days": 10,
        "stop_below_resistance_pct": 1.5,
        "cancel_if_stop_hit_first": False,
    },
    "hammer": {
        "enabled": True,
        "min_lower_wick_to_body": 2.0,
        "max_upper_wick_to_body": 1.0,
        "max_distance_from_support_pct": 1.0,
        "stop_below_low_pct": 0.1,
        "cancel_if_stop_hit_first": True,
    },
    "entry": {"max_above_trigger_pct": 0.4, "valid_days": 3},
    "exit": {"target_risk_multiple": 2.0, "max_holding_days": 10},
    "risk": {
        "risk_per_trade": 500,
        "daily_loss_limit": 1000,
        "total_loss_stop": 2000,
        "money_per_trade": 5000,
        "money_per_trade_is_placeholder": False,
    },
    "costs": {
        "brokerage_pct": 0.1,
        "brokerage_max": 20,
        "brokerage_min": 5,
        "stt_pct": 0.1,
        "exchange_pct": 0.0030699,
        "sebi_per_crore": 10,
        "ipft_pct": 0.0000001,
        "stamp_duty_buy_pct": 0.015,
        "gst_pct": 18,
        "dp_charge_per_sell": 20,
        "slippage_pct": 0.1,
    },
    "backtest": {"start": date(2012, 1, 1), "holdout_start": date(2023, 1, 1), "min_trades": 100, "max_drawdown_pct": 1.0, "max_drawdown_vs_index": False},
    "tax": {"stcg_pct": 20, "ltcg_pct": 12.5, "ltcg_exemption": 125000, "cess_pct": 4, "loss_carry_years": 8},
    "benchmark": {"index_fund_expense_pct": 0.22, "trend_filter_days": 200},
    "situation": {
        "enabled": True,
        "intraday_start": date(2016, 1, 1),
        "results_block_days": 10,
        "rbi_block_days": 2,
        "market_average_days": 200,
        "swing_side_candles": 3,
        "ema_fast_days": 20,
        "sma_mid_days": 50,
        "sma_slow_days": 200,
        "weekly_average_weeks": 30,
        "adx_days": 14,
        "adx_uptrend_min": 25,
        "adx_range_max": 20,
        "rsi_days": 14,
        "volume_average_days": 20,
        "breakout_volume_ratio": 1.5,
        "breakout_rsi_min": 50,
        "breakout_rsi_max": 70,
        "macd_fast_days": 12,
        "macd_slow_days": 26,
        "macd_signal_days": 9,
        "bollinger_days": 20,
        "bollinger_std": 2.0,
        "squeeze_percentile": 20,
        "squeeze_window_days": 120,
        "squeeze_recent_days": 10,
        "retrace_min_pct": 38.2,
        "retrace_max_pct": 61.8,
        "level_tolerance_pct": 1.0,
        "pullback_rsi_min": 40,
        "pullback_rsi_max": 60,
        "range_rsi_max": 45,
        "doji_body_max_pct": 10,
        "shooting_star_upper_to_body": 2.0,
        "shooting_star_lower_to_body": 1.0,
        "bearish_block_days": 5,
        "double_top_days": 120,
        "atr_days": 14,
        "atr_stop_multiple": 0.5,
        "min_reward_risk": 2.0,
        "round_number_step": 50,
        "round_number_zone_pct": 0.5,
        "hour_swing_side_candles": 3,
        "max_spread_pct": 0.1,
    },
    "revision": {
        "charges_filter": False,
        "max_charges_to_risk_pct": 10.0,
        "longer_target": False,
        "target_risk_multiple": 3.0,
        "max_holding_days": 20,
    },
    "momentum": {
        "capital": 500000,
        "holdings": 10,
        "exit_rank": 20,
        "lookback_days": 252,
        "skip_days": 21,
        "market_average_days": 200,
        "vol_target_pct": 12.0,
        "vol_days": 126,
        "max_invested_pct": 100.0,
        "rebalance_band_pct": 25.0,
        "high_days": 252,
        "pause_fall_pct": 25.0,
        "capital_is_placeholder": True,
        "min_monthly_returns": 36,
        "min_completed_trades": 50,
    },
    "invest": {"emergency_months": 6, "trading_cap_pct": 10.0},
    "guard": {"loss_streak_pause": 2, "review_wait_days": 1, "max_charges_to_risk_pct": 10.0, "min_review_note_chars": 20},
}


def path(start: float, *points: float, steps: int) -> list[float]:
    """Closes moving in straight lines from start through each point, `steps` days per line."""
    closes = [float(start)]
    for end in points:
        closes.extend(np.linspace(closes[-1], end, steps + 1)[1:].tolist())
    return closes


def candles_from_closes(closes: list[float], volume: float = BASE_VOLUME, spread: float = 0.5) -> pd.DataFrame:
    """Daily candles that follow `closes`.

    Each day opens 30% of the way from the previous close to its own close, and
    the high and low sit `spread` beyond the body, so a peak close makes a clean
    swing high and a bottom close a clean swing low.
    """
    rows = []
    prev = closes[0]
    for date, close in zip(pd.bdate_range("2026-01-01", periods=len(closes)), closes):
        open_ = prev + 0.3 * (close - prev)
        rows.append(
            {
                "date": date,
                "open": round(open_, 2),
                "high": round(max(open_, close) + spread, 2),
                "low": round(min(open_, close) - spread, 2),
                "close": round(close, 2),
                "volume": volume,
            }
        )
        prev = close
    return validate(pd.DataFrame(rows))


def with_candle(candles: pd.DataFrame, i: int, **values: float) -> pd.DataFrame:
    """A copy of candles with day i changed."""
    changed = candles.copy()
    row = changed.index[i]
    for key, value in values.items():
        changed.loc[row, key] = value
    return validate(changed)


def breakout_candles(**breakout_day: float) -> pd.DataFrame:
    """Swing highs at 100.00 and 99.70 make resistance at 100.00; day 43 closes at 101.00."""
    closes = path(92, 96, 90, 99.5, 93, 99.2, 94, 97, steps=6)
    values = dict(open=97.4, high=101.3, low=97.2, close=101.0, volume=250_000)
    values.update(breakout_day)
    return with_candle(candles_from_closes(closes + [101.0]), -1, **values)


def hammer_candles(**hammer_day: float) -> pd.DataFrame:
    """Swing lows at 90.00 and 90.50 make support at 90.00; day 43 is a hammer with its low at 90.30."""
    closes = path(100, 95, 98, 90.5, 96, 91, 97, 91.6, steps=6)
    values = dict(open=91.2, high=91.7, low=90.3, close=91.5)
    values.update(hammer_day)
    return with_candle(candles_from_closes(closes + [91.5]), -1, **values)


def make_signal(
    trigger: float = 100.0,
    max_buy: float = 100.4,
    stop: float = 98.0,
    cancel_if_stop_hit_first: bool = False,
) -> Signal:
    level = Level("resistance", 99.0, (pd.Timestamp("2026-01-05"), pd.Timestamp("2026-01-20")))
    return Signal(
        symbol="TEST",
        pattern="hammer" if cancel_if_stop_hit_first else "breakout",
        signal_date=pd.Timestamp("2026-02-02"),
        level=level,
        trigger=trigger,
        max_buy=max_buy,
        stop=stop,
        quantity=10,
        planned_loss=24.0,
        tick_size=0.05,
        cancel_if_stop_hit_first=cancel_if_stop_hit_first,
        checks=(),
        disproved_if="",
    )
