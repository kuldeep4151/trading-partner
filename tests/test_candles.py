import pandas as pd
import pytest
from builders import candles_from_closes

from tradeguide.candles import CandleError, load_csv, validate
from tradeguide.settings import PROJECT_ROOT


def test_sample_files_load():
    files = sorted((PROJECT_ROOT / "sample_data").glob("*.csv"))
    assert [f.stem for f in files] == ["DEMOA", "DEMOB", "DEMOC"]
    for f in files:
        candles = load_csv(f)
        assert len(candles) == 500


def test_missing_column_is_an_error():
    candles = candles_from_closes([100, 101, 102]).drop(columns="volume")
    with pytest.raises(CandleError, match="missing columns: volume"):
        validate(candles)


def test_high_below_close_is_an_error():
    candles = candles_from_closes([100, 101, 102])
    candles.loc[1, "high"] = candles.loc[1, "close"] - 1
    with pytest.raises(CandleError, match="impossible candle"):
        validate(candles)


def test_repeated_date_is_an_error():
    candles = candles_from_closes([100, 101, 102])
    candles.loc[2, "date"] = candles.loc[1, "date"]
    with pytest.raises(CandleError, match="repeated date"):
        validate(candles)


def test_newest_first_is_an_error():
    candles = candles_from_closes([100, 101, 102]).iloc[::-1]
    with pytest.raises(CandleError, match="oldest first"):
        validate(candles)


def test_empty_value_is_an_error():
    candles = candles_from_closes([100, 101, 102])
    candles.loc[1, "close"] = pd.NA
    with pytest.raises(CandleError, match="empty values"):
        validate(candles)
