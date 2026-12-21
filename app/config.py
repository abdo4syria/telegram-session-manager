from __future__ import annotations

import base64
import binascii
import os
from dataclasses import dataclass
from functools import lru_cache


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    api_id: int
    api_hash: str
    encryption_key: bytes
    admin_password: str
    session_secret: bytes
    purchase_api_key: str
    cookie_secure: bool = True
    stock_size: int = 5
    order_ttl_seconds: int = 900
    code_ttl_seconds: int = 900
    completion_grace_seconds: int = 120
    sweeper_interval_seconds: int = 30


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"Missing required environment variable: {name}")
    return value


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise ConfigError(f"{name} must be a positive integer")
    return value


def _decode_key(raw: str) -> bytes:
    padded = raw + "=" * (-len(raw) % 4)
    try:
        key = base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as exc:
        raise ConfigError("ENCRYPTION_KEY must be base64-encoded 32 bytes") from exc
    if len(key) != 32:
        raise ConfigError("ENCRYPTION_KEY must decode to exactly 32 bytes")
    return key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        database_url=_required("DATABASE_URL"),
        api_id=int(_required("API_ID")),
        api_hash=_required("API_HASH"),
        encryption_key=_decode_key(_required("ENCRYPTION_KEY")),
        admin_password=_required("ADMIN_PASSWORD"),
        session_secret=_required("SESSION_SECRET").encode("utf-8"),
        purchase_api_key=_required("PURCHASE_API_KEY"),
        cookie_secure=os.environ.get("COOKIE_SECURE", "true").lower() == "true",
        stock_size=_positive_int("STOCK_SIZE", 5),
    )
