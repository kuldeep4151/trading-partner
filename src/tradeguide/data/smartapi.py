"""A minimal Angel One SmartAPI client: log in, read daily candles, log out.

Endpoints, limits and formats are from the official docs at
smartapi.angelone.in/docs, read 2026-12-24:

- Login: POST /rest/auth/angelbroking/user/v1/loginByPassword with clientcode,
  password (the PIN) and totp. The session lasts until 12 midnight.
- Candles: POST /rest/secure/angelbroking/historical/v1/getCandleData with
  exchange, symboltoken, interval ("ONE_DAY"), fromdate and todate as
  "yyyy-MM-dd hh:mm". Each row is [timestamp, open, high, low, close, volume].
  At most 2000 days per request for ONE_DAY. NSE equity daily history goes back
  to 1990. Prices are NOT adjusted for corporate actions.
- Rate limits, per client code: login 1 a second; getCandleData 2 a second,
  40 a minute, 2000 an hour; logout 1 a second. Going over returns 403.

There are deliberately no order, GTT or portfolio calls here.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable

from .secrets import Secrets
from .totp import totp

BASE_URL = "https://apiconnect.angelone.in"
LOGIN_PATH = "/rest/auth/angelbroking/user/v1/loginByPassword"
CANDLES_PATH = "/rest/secure/angelbroking/historical/v1/getCandleData"
LOGOUT_PATH = "/rest/secure/angelbroking/user/v1/logout"

MAX_DAYS_PER_DAILY_REQUEST = 2000
MAX_DAYS_PER_15_MINUTE_REQUEST = 200  # docs: FIFTEEN_MINUTE, 200 days a request; intraday history from 2016
LIMITS = {
    LOGIN_PATH: [(1, 1.0)],
    CANDLES_PATH: [(2, 1.0), (40, 60.0), (2000, 3600.0)],
    LOGOUT_PATH: [(1, 1.0)],
}
# Seconds to wait after a rate-limit or "try after sometime" reply. They add up to
# more than a minute, so a request over the per-minute limit gets a clear window.
RETRY_WAITS = (2.0, 5.0, 15.0, 30.0, 65.0)
RETRY_CODES = {"AB1004", "AB2001", "AB1021"}  # AB1021 "Too many requests" arrives with HTTP 200

# Sends one POST: (url, headers, body, timeout) -> (HTTP status, response body).
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


class SmartApiError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(f"Angel One error {code}: {message}")
        self.code = code


@dataclass(frozen=True)
class Candle:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class IntradayCandle:
    time: datetime  # start of the candle, India time, without a time zone
    open: float
    high: float
    low: float
    close: float
    volume: float


class Throttle:
    """Waits so that no window of `seconds` holds more than `count` requests."""

    def __init__(self, limits: list[tuple[int, float]], clock=time.monotonic, sleep=time.sleep):
        self.limits = limits
        self.clock = clock
        self.sleep = sleep
        self.sent: deque[float] = deque()

    def wait(self) -> None:
        longest = max(seconds for _, seconds in self.limits)
        while True:
            now = self.clock()
            while self.sent and now - self.sent[0] >= longest:
                self.sent.popleft()
            pause = 0.0
            for count, seconds in self.limits:
                recent = [t for t in self.sent if now - t < seconds]
                if len(recent) >= count:
                    pause = max(pause, recent[-count] + seconds - now)
            if pause <= 0:
                self.sent.append(now)
                return
            self.sleep(pause + 0.05)


def urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, TimeoutError) as error:
        raise SmartApiError("network", f"could not reach Angel One ({error.__class__.__name__})") from None


def date_chunks(start: date, end: date, days: int = MAX_DAYS_PER_DAILY_REQUEST) -> list[tuple[date, date]]:
    """Split start..end (both included) into ranges of at most `days` days."""
    chunks = []
    while start <= end:
        last = min(end, start + timedelta(days=days - 1))
        chunks.append((start, last))
        start = last + timedelta(days=1)
    return chunks


class SmartApi:
    """Use as `with SmartApi(secrets) as api:` so the session is always logged out."""

    def __init__(
        self,
        secrets: Secrets,
        transport: Transport = urllib_transport,
        clock=time.monotonic,
        sleep=time.sleep,
        now=time.time,
        timeout: float = 30.0,
    ):
        self._secrets = secrets
        self._transport = transport
        self._sleep = sleep
        self._now = now
        self._timeout = timeout
        self._jwt: str | None = None
        self._throttles = {path: Throttle(limits, clock, sleep) for path, limits in LIMITS.items()}
        local_ip = _local_ip()
        self._device = {"X-ClientLocalIP": local_ip, "X-ClientPublicIP": local_ip, "X-MACAddress": _mac_address()}

    def __repr__(self) -> str:
        return f"SmartApi(logged_in={self._jwt is not None})"

    def __enter__(self) -> SmartApi:
        self.login()
        return self

    def __exit__(self, *exc) -> None:
        self.logout()

    def login(self) -> None:
        body = {
            "clientcode": self._secrets.client_code,
            "password": self._secrets.pin,
            "totp": totp(self._secrets.totp_secret, self._now()),
        }
        data = self._post(LOGIN_PATH, body)
        token = data.get("jwtToken") if isinstance(data, dict) else None
        if not token:
            raise SmartApiError("login", "the reply had no session token")
        self._jwt = token

    def logout(self) -> None:
        if self._jwt is None:
            return
        try:
            self._post(LOGOUT_PATH, {"clientcode": self._secrets.client_code})
        finally:
            self._jwt = None

    def daily_candles(self, exchange: str, token: str, start: date, end: date) -> list[Candle]:
        """Completed daily candles from start to end (both included), oldest first."""
        candles: dict[date, Candle] = {}
        for row in self._rows(exchange, token, start, end, "ONE_DAY", MAX_DAYS_PER_DAILY_REQUEST):
            candle = parse_candle(row)
            candles[candle.date] = candle
        return [candles[d] for d in sorted(candles)]

    def fifteen_minute_candles(self, exchange: str, token: str, start: date, end: date) -> list[IntradayCandle]:
        """15-minute candles from start to end (both included), oldest first."""
        candles: dict[datetime, IntradayCandle] = {}
        for row in self._rows(exchange, token, start, end, "FIFTEEN_MINUTE", MAX_DAYS_PER_15_MINUTE_REQUEST):
            candle = parse_intraday(row)
            candles[candle.time] = candle
        return [candles[t] for t in sorted(candles)]

    def _rows(self, exchange: str, token: str, start: date, end: date, interval: str, days: int):
        if self._jwt is None:
            raise SmartApiError("session", "not logged in")
        for first, last in date_chunks(start, end, days):
            body = {
                "exchange": exchange,
                "symboltoken": token,
                "interval": interval,
                # Market-hours times: the docs give the format as "hh:mm" without
                # saying whether that is a 12- or 24-hour clock.
                "fromdate": f"{first.isoformat()} 09:15",
                "todate": f"{last.isoformat()} 15:30",
            }
            yield from self._post(CANDLES_PATH, body) or []

    def _post(self, path: str, body: dict) -> object:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-UserType": "USER",
            "X-SourceID": "WEB",
            "X-PrivateKey": self._secrets.api_key,
            **self._device,
        }
        if self._jwt is not None:
            headers["Authorization"] = f"Bearer {self._jwt}"
        payload = json.dumps(body).encode()
        for attempt in range(len(RETRY_WAITS) + 1):
            self._throttles[path].wait()
            status, raw = self._transport(BASE_URL + path, headers, payload, self._timeout)
            reply = _json(raw)
            code = str(reply.get("errorcode") or "") if isinstance(reply, dict) else ""
            retry = status in (403, 429) or code in RETRY_CODES
            if retry and attempt < len(RETRY_WAITS):
                self._sleep(RETRY_WAITS[attempt])
                continue
            if status != 200 or not isinstance(reply, dict) or reply.get("status") is not True:
                message = reply.get("message") if isinstance(reply, dict) else None
                raise SmartApiError(code or f"HTTP {status}", str(message or "request failed"))
            return reply.get("data")
        raise AssertionError("unreachable")


def parse_candle(row: list) -> Candle:
    """One getCandleData row, [timestamp, open, high, low, close, volume]. Timestamps are India time."""
    stamp, open_, high, low, close, volume = row
    return Candle(datetime.fromisoformat(stamp).date(), float(open_), float(high), float(low), float(close), float(volume))


def parse_intraday(row: list) -> IntradayCandle:
    """One intraday getCandleData row. The timestamp is the candle's start, India time."""
    stamp, open_, high, low, close, volume = row
    when = datetime.fromisoformat(stamp).replace(tzinfo=None)
    return IntradayCandle(when, float(open_), float(high), float(low), float(close), float(volume))


def _json(raw: bytes) -> object:
    try:
        return json.loads(raw.decode() or "null")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _local_ip() -> str:
    # Connecting a UDP socket sends nothing; it only picks the outgoing interface.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _mac_address() -> str:
    node = uuid.getnode()
    return ":".join(f"{(node >> shift) & 0xFF:02x}" for shift in range(40, -1, -8))
