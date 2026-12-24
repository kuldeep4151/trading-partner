import json
import os
import stat
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from tradeguide.data.adjust import Adjustment, adjust_candles, load_actions
from tradeguide.data.history import fetch_history, last_completed_day, load_history, ranges_to_fetch, repair_slips
from tradeguide.data.instruments import Instrument, find_equities
from tradeguide.data.secrets import SecretsError, load_secrets
from tradeguide.data.smartapi import (
    CANDLES_PATH,
    LOGIN_PATH,
    LOGOUT_PATH,
    Candle,
    SmartApi,
    SmartApiError,
    Throttle,
    date_chunks,
)
from tradeguide.data.store import FetchRunning, Store, delete_local_data, fetch_lock
from tradeguide.data.totp import totp
from tradeguide.data.watchlist import WatchlistError, load_watchlist

# RFC 6238's test key, "12345678901234567890" in base32. Not a real secret.
RFC_KEY = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
FAKE_PIN = "4321-not-real"


# --- TOTP and secrets -------------------------------------------------------


@pytest.mark.parametrize("at, code", [(59, "287082"), (1111111109, "081804"), (2000000000, "279037")])
def test_totp_matches_the_rfc_6238_test_vectors(at, code):
    assert totp(RFC_KEY, at) == code


def write_secrets(tmp_path, mode=0o600, **values):
    fields = {"api_key": "key-not-real", "client_code": "A000", "pin": FAKE_PIN, "totp_secret": RFC_KEY, **values}
    path = tmp_path / "secrets.toml"
    path.write_text("".join(f'{k} = "{v}"\n' for k, v in fields.items()))
    os.chmod(path, mode)
    return path


def test_secrets_load_and_never_show_in_repr(tmp_path):
    secrets = load_secrets(write_secrets(tmp_path))
    assert secrets.pin == FAKE_PIN
    assert FAKE_PIN not in repr(secrets) and "key-not-real" not in repr(secrets)


def test_missing_secrets_file_says_how_to_make_it(tmp_path):
    with pytest.raises(SecretsError, match="secrets.example.toml"):
        load_secrets(tmp_path / "secrets.toml")


def test_secrets_readable_by_others_are_refused(tmp_path):
    with pytest.raises(SecretsError, match="chmod 600"):
        load_secrets(write_secrets(tmp_path, mode=0o644))


def test_empty_secret_is_named_but_no_value_is_shown(tmp_path):
    with pytest.raises(SecretsError) as error:
        load_secrets(write_secrets(tmp_path, pin=""))
    assert "pin" in str(error.value) and RFC_KEY not in str(error.value)


def test_a_six_digit_code_instead_of_the_totp_key_is_refused(tmp_path):
    with pytest.raises(SecretsError, match="base32") as error:
        load_secrets(write_secrets(tmp_path, totp_secret="123456"))
    assert "123456" not in str(error.value)


# --- SmartAPI client with a fake network --------------------------------------


class FakeAngel:
    """Records each request and answers from a queue of (status, json) per path."""

    def __init__(self, replies):
        self.replies = {path: list(answers) for path, answers in replies.items()}
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        path = url.removeprefix("https://apiconnect.angelone.in")
        self.requests.append((path, headers, json.loads(body)))
        status, reply = self.replies[path].pop(0)
        return status, json.dumps(reply).encode()


def ok(data):
    return 200, {"status": True, "message": "SUCCESS", "errorcode": "", "data": data}


LOGIN_OK = ok({"jwtToken": "jwt-not-real", "refreshToken": "r", "feedToken": "f"})


def client(tmp_path, fake):
    return SmartApi(load_secrets(write_secrets(tmp_path)), transport=fake, sleep=lambda s: None, now=lambda: 59)


def test_login_sends_pin_and_current_totp_then_uses_the_token(tmp_path):
    rows = [["2026-02-02T00:00:00+05:30", 100, 102, 99, 101, 5000]]
    fake = FakeAngel({LOGIN_PATH: [LOGIN_OK], CANDLES_PATH: [ok(rows)], LOGOUT_PATH: [ok(None)]})
    with client(tmp_path, fake) as api:
        candles = api.daily_candles("NSE", "2885", date(2026, 2, 2), date(2026, 2, 2))
    (_, login_headers, login_body), (_, candle_headers, candle_body), (logout_path, _, _) = fake.requests
    assert login_body == {"clientcode": "A000", "password": FAKE_PIN, "totp": "287082"}
    assert login_headers["X-PrivateKey"] == "key-not-real" and "Authorization" not in login_headers
    assert candle_headers["Authorization"] == "Bearer jwt-not-real"
    assert candle_body == {
        "exchange": "NSE",
        "symboltoken": "2885",
        "interval": "ONE_DAY",
        "fromdate": "2026-02-02 09:15",
        "todate": "2026-02-02 15:30",
    }
    assert candles == [Candle(date(2026, 2, 2), 100, 102, 99, 101, 5000)]
    assert logout_path == LOGOUT_PATH


def test_fifteen_minute_candles_use_200_day_requests_and_keep_the_time(tmp_path):
    rows = [["2016-01-04T09:15:00+05:30", 100, 101, 99.5, 100.5, 1200]]
    fake = FakeAngel({LOGIN_PATH: [LOGIN_OK], CANDLES_PATH: [ok(rows), ok([])]})
    api = client(tmp_path, fake)
    api.login()
    candles = api.fifteen_minute_candles("NSE", "2885", date(2016, 1, 1), date(2016, 8, 1))
    bodies = [body for path, _, body in fake.requests if path == CANDLES_PATH]
    assert [b["interval"] for b in bodies] == ["FIFTEEN_MINUTE", "FIFTEEN_MINUTE"]
    assert bodies[0]["todate"] == "2016-07-18 15:30"  # 200 days from 2016-01-01
    assert candles[0].time == datetime(2016, 1, 4, 9, 15)


def test_intraday_store_round_trip(tmp_path):
    from tradeguide.data.smartapi import IntradayCandle

    store = Store(tmp_path / "market.sqlite")
    store.save_intraday("TCS", [IntradayCandle(datetime(2016, 1, 4, 9, 15), 1, 2, 0.5, 1.5, 10),
                                IntradayCandle(datetime(2016, 1, 5, 9, 15), 1, 2, 0.5, 1.6, 10)])
    one_day = store.intraday("TCS", date(2016, 1, 4), date(2016, 1, 4))
    assert one_day["close"].tolist() == [1.5]
    assert ranges_to_fetch(store, "TCS", date(2016, 1, 1), date(2016, 2, 1), "fetched_15m") == [(date(2016, 1, 1), date(2016, 2, 1))]


def test_long_ranges_are_split_into_2000_day_requests():
    chunks = date_chunks(date(2011, 1, 1), date(2026, 12, 22))
    assert len(chunks) == 3
    assert all((last - first).days + 1 <= 2000 for first, last in chunks)
    assert chunks[0][0] == date(2011, 1, 1) and chunks[-1][1] == date(2026, 12, 22)
    assert all(b[0] - a[1] == timedelta(days=1) for a, b in zip(chunks, chunks[1:]))


def test_rate_limited_requests_are_retried(tmp_path):
    fake = FakeAngel({LOGIN_PATH: [LOGIN_OK], CANDLES_PATH: [(403, {"message": "Access denied"}), ok([])]})
    api = client(tmp_path, fake)
    api.login()
    assert api.daily_candles("NSE", "2885", date(2026, 2, 2), date(2026, 2, 3)) == []
    assert len(fake.requests) == 3


def test_too_many_requests_error_code_is_retried(tmp_path):
    busy = (200, {"status": False, "message": "Too many requests", "errorcode": "AB1021"})
    fake = FakeAngel({LOGIN_PATH: [LOGIN_OK], CANDLES_PATH: [busy, ok([])]})
    api = client(tmp_path, fake)
    api.login()
    assert api.daily_candles("NSE", "2885", date(2026, 2, 2), date(2026, 2, 3)) == []


def test_an_angel_one_error_is_raised_without_secrets(tmp_path):
    fake = FakeAngel({LOGIN_PATH: [(200, {"status": False, "message": "Invalid totp", "errorcode": "AB1050"})]})
    with pytest.raises(SmartApiError) as error:
        client(tmp_path, fake).login()
    assert error.value.code == "AB1050"
    assert FAKE_PIN not in str(error.value) and "key-not-real" not in str(error.value)


def test_throttle_keeps_to_2_a_second_and_40_a_minute():
    now = [0.0]
    sent = []

    def sleep(seconds):
        now[0] += seconds

    throttle = Throttle([(2, 1.0), (40, 60.0)], clock=lambda: now[0], sleep=sleep)
    for _ in range(45):
        throttle.wait()
        sent.append(now[0])
    assert all(b - a >= 1.0 for a, b in zip(sent, sent[2:]))
    assert all(b - a >= 60.0 for a, b in zip(sent, sent[40:]))


# --- Instruments and watchlist ---------------------------------------------


def test_equity_token_and_tick_size_in_rupees():
    rows = [
        {"token": "2885", "symbol": "RELIANCE-EQ", "name": "RELIANCE", "exch_seg": "NSE", "tick_size": "10.000000"},
        {"token": "500325", "symbol": "RELIANCE", "name": "RELIANCE", "exch_seg": "BSE", "tick_size": "5.000000"},
        {"token": "11536", "symbol": "TCS-EQ", "name": "TCS", "exch_seg": "NSE", "tick_size": "5.000000"},
    ]
    found, missing = find_equities(rows, ["RELIANCE", "TCS", "NOPE"])
    assert found == [Instrument("RELIANCE", "2885", "NSE", "RELIANCE", 0.10), Instrument("TCS", "11536", "NSE", "TCS", 0.05)]
    assert missing == ["NOPE"]


def test_niftyindices_csv_with_a_byte_order_mark(tmp_path):
    path = tmp_path / "nifty50.csv"
    path.write_text(
        "﻿Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Tata Consultancy Services Ltd.,Information Technology,TCS,EQ,INE467B01029\n"
        "Mahindra & Mahindra Ltd.,Automobile,M&M,EQ,INE101A01026\n",
        encoding="utf-8",
    )
    assert [w.symbol for w in load_watchlist(path)] == ["M&M", "TCS"]


def test_missing_watchlist_says_where_to_get_it(tmp_path):
    with pytest.raises(WatchlistError, match="niftyindices.com"):
        load_watchlist(tmp_path / "nifty50.csv")


# --- Store ------------------------------------------------------------------


def test_store_round_trip_is_private_and_deletable(tmp_path):
    path = tmp_path / "data" / "market.sqlite"
    store = Store(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    store.save_instruments([Instrument("TCS", "11536", "NSE", "TCS", 0.05)])
    store.save_candles("TCS", [Candle(date(2026, 2, 2), 1, 2, 0.5, 1.5, 10)])
    store.record_fetch("TCS", date(2011, 1, 1), date(2026, 2, 2))
    assert store.instruments()["TCS"].tick_size == 0.05
    assert store.candles("TCS")["close"].tolist() == [1.5]
    assert store.fetched_range("TCS") == (date(2011, 1, 1), date(2026, 2, 2))
    assert delete_local_data(path) == [path]
    assert not path.exists()


def test_a_second_fetch_cannot_start_while_one_runs(tmp_path):
    lock = tmp_path / "fetch.lock"
    with fetch_lock(lock):
        with pytest.raises(FetchRunning):
            with fetch_lock(lock):
                pass
    with fetch_lock(lock):  # free again once the first finishes
        pass


def test_only_missing_dates_are_asked_for(tmp_path):
    store = Store(tmp_path / "market.sqlite")
    assert ranges_to_fetch(store, "TCS", date(2011, 1, 1), date(2026, 2, 2)) == [(date(2011, 1, 1), date(2026, 2, 2))]
    store.record_fetch("TCS", date(2012, 1, 1), date(2026, 1, 30))
    assert ranges_to_fetch(store, "TCS", date(2011, 1, 1), date(2026, 2, 2)) == [
        (date(2011, 1, 1), date(2011, 12, 31)),
        (date(2026, 1, 31), date(2026, 2, 2)),
    ]


def test_todays_candle_counts_only_after_4pm_india_time():
    india = timezone(timedelta(hours=5, minutes=30))
    assert last_completed_day(datetime(2026, 2, 2, 15, 59, tzinfo=india)) == date(2026, 2, 1)
    assert last_completed_day(datetime(2026, 2, 2, 16, 0, tzinfo=india)) == date(2026, 2, 2)


def test_fetch_stores_candles_and_skips_up_to_date_shares(tmp_path):
    class Api:
        calls = 0

        def daily_candles(self, exchange, token, first, last):
            Api.calls += 1
            return [Candle(first, 1, 2, 0.5, 1.5, 10), Candle(last + timedelta(days=1), 1, 2, 0.5, 1.5, 10)]

    store = Store(tmp_path / "market.sqlite")
    tcs = Instrument("TCS", "11536", "NSE", "TCS", 0.05)
    lines = []
    fetch_history(Api(), store, [tcs], date(2026, 2, 2), date(2026, 2, 6), lines.append)
    fetch_history(Api(), store, [tcs], date(2026, 2, 2), date(2026, 2, 6), lines.append)
    assert Api.calls == 1
    assert len(store.candles("TCS")) == 1  # the candle after `end` (an unfinished day) is dropped
    assert lines == ["TCS: 1 candles", "TCS: up to date"]


# --- Corporate actions ------------------------------------------------------


def bonus_candles():
    """Trades near 200, then a 1:1 bonus: the price halves overnight."""
    dates = pd.bdate_range("2026-01-05", periods=4)
    rows = [(200, 202, 198, 201), (201, 203, 199, 200), (100.5, 101, 99.5, 100), (100, 101, 99, 100.5)]
    return pd.DataFrame(
        [dict(date=d, open=o, high=h, low=lo, close=c, volume=1000) for d, (o, h, lo, c) in zip(dates, rows)]
    ).astype({c: float for c in ("open", "high", "low", "close", "volume")})


def test_a_1_to_1_bonus_is_detected_and_earlier_prices_halved():
    adjusted, applied, unexplained = adjust_candles("ABC", bonus_candles(), [])
    assert [(a.ex_date, a.factor, a.source) for a in applied] == [(date(2026, 1, 7), 0.5, "detected")]
    assert adjusted["close"].tolist() == [100.5, 100.0, 100.0, 100.5]
    assert adjusted["volume"].tolist() == [2000, 2000, 1000, 1000]
    assert unexplained == []


def test_a_factor_of_1_in_the_file_marks_a_real_move():
    real = Adjustment("ABC", date(2026, 1, 7), 1.0, "file", "real fall")
    adjusted, applied, unexplained = adjust_candles("ABC", bonus_candles(), [real])
    assert applied == [] and unexplained == []
    assert adjusted["close"].tolist() == bonus_candles()["close"].tolist()


def test_a_big_gap_matching_no_usual_ratio_is_unexplained():
    candles = bonus_candles()
    candles.loc[2:, ["open", "high", "low", "close"]] *= 1.42  # a 29% fall: no usual split or bonus
    _, applied, unexplained = adjust_candles("ABC", candles, [])
    assert applied == [] and [u.date for u in unexplained] == [date(2026, 1, 7)]


def test_unexplained_gaps_leave_the_share_out_of_the_backtest(tmp_path):
    store = Store(tmp_path / "market.sqlite")
    store.save_instruments([Instrument("ABC", "1", "NSE", "ABC", 0.05)])
    candles = bonus_candles()
    candles.loc[2:, ["open", "high", "low", "close"]] *= 1.42
    store.save_candles("ABC", [Candle(r.date.date(), r.open, r.high, r.low, r.close, r.volume) for r in candles.itertuples()])
    series, problems = load_history(store, ["ABC"], [])
    assert series == {}
    assert "corporate_actions.csv" in problems[0].reason


def test_a_low_5_paise_above_the_open_is_moved_to_the_open():
    """SBILIFE on 2023-03-03 in Angel One's data: open 1100.15, low 1100.20."""
    candles = pd.DataFrame(
        {"date": pd.to_datetime(["2023-03-03"]), "open": [1100.15], "high": [1132.70], "low": [1100.20],
         "close": [1129.25], "volume": [922306.0]}
    )
    fixed, days = repair_slips(candles)
    assert fixed["low"].tolist() == [1100.15]
    assert days == (date(2023, 3, 3),)


def test_a_large_mismatch_is_not_repaired():
    candles = pd.DataFrame(
        {"date": pd.to_datetime(["2023-03-03"]), "open": [100.0], "high": [110.0], "low": [101.0],
         "close": [105.0], "volume": [1.0]}
    )
    fixed, days = repair_slips(candles)
    assert days == () and fixed["low"].tolist() == [101.0]


def test_project_corporate_actions_file_loads():
    assert isinstance(load_actions(), list)
