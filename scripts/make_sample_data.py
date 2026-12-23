"""Write made-up daily candles to sample_data/. The output is committed.

    python scripts/make_sample_data.py

The prices are a seeded random walk, not real shares. Running it again gives
the same files.
"""

from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "sample_data"
SHARES = {"DEMOA": (480.0, 11), "DEMOB": (1520.0, 22), "DEMOC": (260.0, 33)}
DAYS = 500
TICK = 0.05


def to_tick(values: np.ndarray, rounding=np.round) -> np.ndarray:
    return np.round(rounding(values / TICK) * TICK, 2)


def make(start_price: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0004, 0.016, DAYS)
    close = start_price * np.exp(np.cumsum(returns))
    prev = np.concatenate([[start_price], close[:-1]])
    open_ = prev * np.exp(rng.normal(0, 0.004, DAYS))
    top = np.maximum(open_, close) * np.exp(np.abs(rng.normal(0, 0.008, DAYS)))
    bottom = np.minimum(open_, close) * np.exp(-np.abs(rng.normal(0, 0.008, DAYS)))
    volume = 400_000 * np.exp(rng.normal(0, 0.3, DAYS)) * (1 + 30 * np.abs(returns))
    open_, close = to_tick(open_), to_tick(close)
    return pd.DataFrame(
        {
            "date": pd.bdate_range(end="2026-12-22", periods=DAYS).date,
            "open": open_,
            "high": np.maximum(to_tick(top, np.ceil), np.maximum(open_, close)),
            "low": np.minimum(to_tick(bottom, np.floor), np.minimum(open_, close)),
            "close": close,
            "volume": volume.astype(int),
        }
    )


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, (price, seed) in SHARES.items():
        make(price, seed).to_csv(OUT / f"{name}.csv", index=False)
        print(f"wrote {OUT / name}.csv")
