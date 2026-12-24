from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tradeguide.data.instruments import NIFTY_50_INDEX, Instrument
from tradeguide.data.smartapi import Candle
from tradeguide.data.store import Store
from tradeguide.paper import PaperBook, PaperError, fingerprint, render, start, update

SYMBOLS = [f"S{i:02}" for i in range(14)]


def fill_store(store: Store, end="2027-03-31"):
    """Made-up daily candles for 14 shares and the index, mid-2025 to early 2027."""
    days = pd.bdate_range("2025-06-02", end)
    rng = np.random.default_rng(11)
    store.save_instruments([Instrument(s, str(i), "NSE", s, 0.05) for i, s in enumerate(SYMBOLS)] + [NIFTY_50_INDEX])
    for k, symbol in enumerate(SYMBOLS + [NIFTY_50_INDEX.symbol]):
        drift = 0.0002 * (k % 7) if symbol != NIFTY_50_INDEX.symbol else 0.0003
        closes = 100 * np.cumprod(1 + drift + rng.normal(0, 0.01, len(days)))
        store.save_candles(symbol, [Candle(d.date(), c, c * 1.005, c * 0.995, c, 1000) for d, c in zip(days, closes)])


@pytest.fixture
def book(tmp_path):
    return PaperBook(tmp_path / "paper")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "market.sqlite")
    fill_store(s)
    return s


def test_the_paper_test_starts_only_once(book, settings):
    start(book, settings, date(2026, 12, 24))
    with pytest.raises(PaperError, match="cannot be restarted"):
        start(book, settings, date(2026, 12, 25))


def test_it_cannot_start_after_its_registered_first_decision(book, settings):
    with pytest.raises(PaperError, match="has passed"):
        start(book, settings, date(2027, 2, 1))


def test_changed_rules_stop_the_paper_test(book, settings, store):
    start(book, settings, date(2026, 12, 24))
    changed = replace(settings, momentum=replace(settings.momentum, vol_target_pct=15.0))
    assert fingerprint(changed) != fingerprint(settings)
    with pytest.raises(PaperError, match="changed"):
        update(book, changed, store, set(SYMBOLS), date(2027, 4, 1))


def test_frozen_candles_are_never_rewritten(book):
    first = pd.DataFrame({"date": pd.to_datetime(["2027-01-04"]), "open": [100.0], "high": [101.0], "low": [99.0],
                          "close": [100.5], "volume": [10.0]})
    later = first.assign(close=[50.25])  # a re-adjusted copy of the same day
    assert book.freeze("A", first, date(2027, 1, 5)) == 1
    assert book.freeze("A", later, date(2027, 2, 1)) == 0
    assert book.frozen("A")["close"].tolist() == [100.5]


def test_members_are_recorded_when_first_seen_and_kept(book, settings, tmp_path):
    growing = Store(tmp_path / "growing.sqlite")
    fill_store(growing, end="2027-01-05")
    start(book, settings, date(2026, 12, 24))
    update(book, settings, growing, set(SYMBOLS), date(2027, 1, 5))
    first = book.members()[date(2026, 12, 31)]
    fill_store(growing, end="2027-02-02")  # a month later, with more candles
    update(book, settings, growing, set(SYMBOLS[:5]), date(2027, 2, 2))  # the list changed meanwhile
    assert book.members()[date(2026, 12, 31)] == first == frozenset(SYMBOLS)
    assert book.members()[date(2027, 1, 29)] == frozenset(SYMBOLS[:5])


def test_waiting_until_the_first_month_end(book, settings, tmp_path):
    early = Store(tmp_path / "early.sqlite")
    fill_store(early, end="2026-12-24")
    start(book, settings, date(2026, 12, 24))
    summary = update(book, settings, early, set(SYMBOLS), date(2026, 12, 24))
    assert summary["status"] == "waiting" and "December 2026" in summary["detail"]
    assert "Waiting" in render(summary)


def test_paper_run_trades_d_and_f_from_the_first_decision(book, settings, store):
    start(book, settings, date(2026, 12, 24))
    summary = update(book, settings, store, set(SYMBOLS), date(2027, 4, 1))
    assert summary["status"] == "running" and summary["started"] == "2027-01-01"
    d, f = summary["strategies"]["D"], summary["strategies"]["F"]
    assert d["months"] >= 2 and not d["judgeable"]  # far from 36 monthly returns
    assert d["holdings"] and all(h["bought"] >= "2027-01-01" for h in d["holdings"])
    assert summary["index_value"] > 0 and f["value"] > 0
    assert "No real money" in render(summary)
