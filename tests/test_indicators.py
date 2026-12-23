import math

import pandas as pd
import pytest

from tradeguide.indicators import average_volume_before, rsi, sma


def test_sma_includes_the_current_day():
    result = sma(pd.Series([1.0, 2.0, 3.0, 4.0]), 3)
    assert math.isnan(result[1])
    assert result[2] == 2.0
    assert result[3] == 3.0


def test_average_volume_leaves_out_the_current_day():
    result = average_volume_before(pd.Series([100.0, 200.0, 300.0, 1000.0]), 3)
    assert math.isnan(result[2])
    assert result[3] == 200.0  # days 0-2 only, not the 1000 on day 3


def test_rsi_matches_a_hand_worked_example():
    # Period 2, closes 10, 11, 10.5, 11.5, 11. Changes +1, -0.5, +1, -0.5.
    # Seed: gain 0.5, loss 0.25 -> RS 2 -> 66.67.
    # Next: gain (0.5 + 1) / 2 = 0.75, loss 0.25 / 2 = 0.125 -> RS 6 -> 85.71.
    # Next: gain 0.75 / 2 = 0.375, loss (0.125 + 0.5) / 2 = 0.3125 -> RS 1.2 -> 54.55.
    result = rsi(pd.Series([10, 11, 10.5, 11.5, 11]), period=2)
    assert math.isnan(result[0]) and math.isnan(result[1])
    assert result[2] == pytest.approx(66.6667, abs=1e-4)
    assert result[3] == pytest.approx(85.7143, abs=1e-4)
    assert result[4] == pytest.approx(54.5455, abs=1e-4)


def test_rsi_is_100_with_only_gains_and_0_with_only_losses():
    assert rsi(pd.Series(range(1, 30)), 14).iloc[-1] == 100.0
    assert rsi(pd.Series(range(30, 1, -1)), 14).iloc[-1] == 0.0


def test_rsi_is_50_when_price_never_moves():
    assert rsi(pd.Series([100.0] * 20), 14).iloc[-1] == 50.0


def test_rsi_needs_period_plus_one_closes():
    result = rsi(pd.Series(range(1, 16)), 14)
    assert result.isna().sum() == 14
    assert not math.isnan(result.iloc[14])
