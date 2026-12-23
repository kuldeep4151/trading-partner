"""Daily candles: loading and checking.

A candle table is a pandas DataFrame with one row per completed trading day,
oldest first, and the columns in COLUMNS. Every other module assumes a table
that has passed validate().
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class CandleError(ValueError):
    """The candle data is incomplete or impossible."""


def load_csv(path: Path | str) -> pd.DataFrame:
    return validate(pd.read_csv(path))


def validate(candles: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in COLUMNS if c not in candles.columns]
    if missing:
        raise CandleError(f"missing columns: {', '.join(missing)}")
    df = candles[COLUMNS].copy()
    df["date"] = pd.to_datetime(df["date"])
    for col in COLUMNS[1:]:
        df[col] = pd.to_numeric(df[col]).astype(float)
    if df.isna().any().any():
        raise CandleError("candles contain empty values")
    if df["date"].duplicated().any():
        raise CandleError("candles contain a repeated date")
    if not df["date"].is_monotonic_increasing:
        raise CandleError("candles must be oldest first")
    body_top = df[["open", "close"]].max(axis=1)
    body_bottom = df[["open", "close"]].min(axis=1)
    bad = (df["high"] < body_top) | (df["low"] > body_bottom) | (df["low"] <= 0) | (df["volume"] < 0)
    if bad.any():
        first = df.loc[bad, "date"].iloc[0].date()
        raise CandleError(f"impossible candle on {first}: high below the body, low above it, or a price at or below 0")
    return df.reset_index(drop=True)
