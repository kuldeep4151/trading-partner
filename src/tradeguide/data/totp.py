"""Time-based one-time codes (RFC 6238) for the daily SmartAPI login."""

from __future__ import annotations

import hashlib
import hmac
import struct
import time

from .secrets import totp_key


def totp(secret: str, at: float | None = None, digits: int = 6, step: int = 30) -> str:
    """The code an authenticator app shows for this base32 secret at time `at` (default now)."""
    counter = int((time.time() if at is None else at) // step)
    digest = hmac.new(totp_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**digits).zfill(digits)
