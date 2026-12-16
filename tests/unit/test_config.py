import base64

import pytest

from app.config import ConfigError, get_settings


def _env(monkeypatch, **overrides):
    values = {
        "DATABASE_URL": "postgresql+psycopg://u:p@localhost/db",
        "API_ID": "12345",
        "API_HASH": "0123456789abcdef0123456789abcdef",
        "ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode(),
        "ADMIN_PASSWORD": "admin-pass",
        "SESSION_SECRET": "session-secret",
        "PURCHASE_API_KEY": "purchase-key",
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


def test_get_settings_reads_environment(monkeypatch):
    _env(monkeypatch)
    settings = get_settings()
    assert settings.api_id == 12345
    assert settings.encryption_key == b"k" * 32
    assert settings.stock_size == 5
    assert settings.order_ttl_seconds == 900


def test_get_settings_reads_stock_size(monkeypatch):
    _env(monkeypatch, STOCK_SIZE="25")
    assert get_settings().stock_size == 25


def test_get_settings_rejects_invalid_stock_size(monkeypatch):
    _env(monkeypatch, STOCK_SIZE="0")
    with pytest.raises(ConfigError):
        get_settings()


def test_get_settings_requires_database_url(monkeypatch):
    _env(monkeypatch, DATABASE_URL="")
    with pytest.raises(ConfigError):
        get_settings()


def test_get_settings_rejects_short_encryption_key(monkeypatch):
    _env(monkeypatch, ENCRYPTION_KEY=base64.b64encode(b"short").decode())
    with pytest.raises(ConfigError):
        get_settings()
