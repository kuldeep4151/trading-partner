"""Read the Angel One login details from config/secrets.toml.

The values are never printed, logged or put into an error message. The file
must be readable by you alone (chmod 600).
"""

from __future__ import annotations

import base64
import binascii
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from ..settings import PROJECT_ROOT

SECRETS_PATH = PROJECT_ROOT / "config" / "secrets.toml"
KEYS = ("api_key", "client_code", "pin", "totp_secret")


class SecretsError(ValueError):
    """The secrets file is missing, unsafe or incomplete. The message never contains a secret."""


@dataclass(frozen=True)
class Secrets:
    api_key: str = field(repr=False)
    client_code: str = field(repr=False)
    pin: str = field(repr=False)
    totp_secret: str = field(repr=False)

    def __repr__(self) -> str:
        return "Secrets(<hidden>)"


def load_secrets(path: Path | str = SECRETS_PATH) -> Secrets:
    path = Path(path)
    if not path.exists():
        raise SecretsError(
            f"{path} does not exist. Copy config/secrets.example.toml to config/secrets.toml, "
            "fill it in yourself, then run: chmod 600 config/secrets.toml"
        )
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SecretsError(f"{path} can be read by other users of this computer. Run: chmod 600 {path}")
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError:
        # The parser's message can quote the line it failed on, so it is not shown.
        raise SecretsError(f"{path} is not valid TOML. Compare it with config/secrets.example.toml.") from None
    unknown = sorted(set(raw) - set(KEYS))
    empty = [key for key in KEYS if not isinstance(raw.get(key), str) or not raw[key].strip()]
    if unknown:
        raise SecretsError(f"{path} has unknown keys: {', '.join(unknown)}")
    if empty:
        raise SecretsError(f"{path} is missing or has empty values for: {', '.join(empty)}")
    secrets = Secrets(**{key: raw[key].strip() for key in KEYS})
    try:
        totp_key(secrets.totp_secret)
    except ValueError:
        raise SecretsError(
            f"totp_secret in {path} is not a valid base32 key. Use the key shown when you enabled TOTP "
            "for SmartAPI, not a 6-digit code."
        ) from None
    return secrets


def totp_key(secret: str) -> bytes:
    """Decode a base32 TOTP key, ignoring spaces and letter case."""
    cleaned = secret.replace(" ", "").upper()
    cleaned += "=" * (-len(cleaned) % 8)
    try:
        return base64.b32decode(cleaned)
    except (binascii.Error, ValueError):
        raise ValueError("not base32") from None
