from datetime import datetime, timedelta, UTC

import pytest
from fastapi import HTTPException

from app.security import require_api_key, sign_admin_cookie, verify_admin_cookie

SECRET = b"secret-value"
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def test_signed_cookie_verifies():
    token = sign_admin_cookie(SECRET, NOW)
    assert verify_admin_cookie(SECRET, token, NOW + timedelta(minutes=5))


def test_cookie_rejects_tampering():
    token = sign_admin_cookie(SECRET, NOW)
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert not verify_admin_cookie(SECRET, tampered, NOW)


def test_cookie_rejects_wrong_secret():
    token = sign_admin_cookie(SECRET, NOW)
    assert not verify_admin_cookie(b"other-secret", token, NOW)


def test_cookie_expires_after_twelve_hours():
    token = sign_admin_cookie(SECRET, NOW)
    assert not verify_admin_cookie(SECRET, token, NOW + timedelta(hours=13))


def test_require_api_key_rejects_missing_key():
    with pytest.raises(HTTPException) as exc:
        require_api_key("")
    assert exc.value.status_code == 401
