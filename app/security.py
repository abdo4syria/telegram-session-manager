from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from datetime import datetime, UTC

from fastapi import Header, HTTPException, Request

from app.config import get_settings

ADMIN_COOKIE_NAME = "admin_session"
ADMIN_COOKIE_MAX_AGE = 12 * 60 * 60


def _cookie_secure(settings) -> bool:
    return bool(getattr(settings, "cookie_secure", True))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_admin_cookie(secret: bytes, issued_at: datetime) -> str:
    payload = str(int(issued_at.timestamp())).encode("ascii")
    signature = hmac.new(secret, payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(signature)}"


def verify_admin_cookie(secret: bytes, token: str, now: datetime) -> bool:
    try:
        payload_b64, signature_b64 = token.split(".")
        payload = _unb64(payload_b64)
        signature = _unb64(signature_b64)
    except (ValueError, binascii.Error):
        return False
    expected = hmac.new(secret, payload, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, signature):
        return False
    try:
        issued_at = int(payload.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        return False
    age = now.timestamp() - issued_at
    return 0 <= age <= ADMIN_COOKIE_MAX_AGE


def is_admin(request: Request) -> bool:
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        return False
    settings = get_settings()
    return verify_admin_cookie(settings.session_secret, token, datetime.now(UTC))


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(status_code=401, detail="admin authentication required")


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = get_settings().purchase_api_key
    if not expected or not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid api key")
