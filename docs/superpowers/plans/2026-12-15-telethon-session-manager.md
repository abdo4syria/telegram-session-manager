# Telethon Session Manager — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** بناء نظام ويب بمدير واحد، يستضيف على Render (الخطة المجانية) + Postgres خارجية، يحفظ حتى 5 جلسات تيليجرام مشفّرة، ويعرض كود التحقق للمشتري عبر API عند وصوله، مع إتمام الطلب عند التقاط إشعار «تسجيل دخول جديد».

**Architecture:** عملية واحدة (FastAPI + Uvicorn) على Render، فيها `SessionManager` يدير حتى 5 `TelegramClient`، و`CodeWatcher` يلتقط رسائل النظام فقط (chat id 777000)، و`RealtimeHub` يبثّ الأحداث للوحة التحكم عبر WebSocket. البيانات (الجلسات والأكواد المشفّرة + بيانات الطلبات) في PostgreSQL خارجية عبر SQLAlchemy 2.0، وتخصيص الوحدة يتم في معاملة واحدة مع `SELECT ... FOR UPDATE SKIP LOCKED` لضمان عدم منح نفس الوحدة لطلبين.

**Tech Stack:** Python 3.12 · Telethon 1.46.0 · FastAPI 0.168.1 · SQLAlchemy 2.1.10 · psycopg 3.3.10 · cryptography 51.0.1 · Uvicorn 0.57.0 · Jinja2 3.1.6 · python-multipart 0.0.34 · httpx 0.29.0 · pytest 9.2.0 · ruff 0.17.7

**Spec:** `docs/superpowers/specs/2026-12-15-telethon-session-manager-design.md`

## Global Constraints

- Python `3.12` عبر ملف `.python-version` في جذر المستودع (بدون رقم تصحيح؛ Render يستخدم أحدث تصحيح لـ 3.12).
- تثبيت الإصدارات في `requirements.txt` بصيغة `==` للأرقام المذكورة أعلاه، و`requirements-dev.txt` يضيف `pytest` و`ruff`.
- الأسرار كلها في متغيرات البيئة فقط: `DATABASE_URL`, `API_ID`, `API_HASH`, `ENCRYPTION_KEY`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `PURCHASE_API_KEY`.
- `ENCRYPTION_KEY`: base64 لـ 32 بايت بالضبط؛ التشفير `AES-256-GCM` مع nonce عشوائي 12 بايت لكل قيمة.
- `order_token` (32 بايت عشوائية) يُعرض مرة واحدة عند إنشاء الطلب، ولا يُخزَّن إلا بصمة SHA-256 له.
- حجم المخزون `5` وحدات برقوم `slot_number` من 1 إلى 5.
- مهلة الطلب `900` ثانية (15 دقيقة)، مهلة الكود `900` ثانية، مهلة السماح بعد الإتمام `120` ثانية، دورة الـ sweeper `30` ثانية.
- كل حساب يُرفع كحزمة ZIP: أزواج مسطّحة `<phone>.session` + `<phone>.json`، وقد تحتوي حزمة واحدة عدة حسابات.
- ملف JSON يحوي `password` = كلمة مرور التحقق بخطوتين (إلزامية) و`twoFA` = علم منطقي؛ بقية الحقول تُحفظ في `metadata_json` بلا `password`.
- عند تخصيص وحدة لطلب: تُحذف كلمة مرور التحقق بخطوتين من نسختها المخزّنة فورًا (`twofa_password_encrypted = NULL`).
- إذا انتهت المهلة دون وصول كود: تعود الوحدة للمخزون مع **استعادة** كلمة المرور المحذوفة.
- عند اكتمال الطلب: الوحدة تصبح `sold` + `archived_at` ولا تظهر في المخزون ولا تُخصَّص مجددًا.
- انتهاء المهلة مع وجود كود ⇒ الطلب `completed` (لا `expired`) والوحدة تُباع وتُؤرشف.
- ترويسات المصادقة: `X-API-Key` لإنشاء الطلب، `X-Order-Token` لقراءة/إلغاء الطلب.
- ممنوع منعًا صريحًا تسجيلSession أو الكود أو التوكن أو `API_HASH` أو `ENCRYPTION_KEY` في الـ logs أو في `audit_log`.
- الاستجابات التي تعرض كودًا أو جلسة تُرجع `Cache-Control: no-store`.
- كل صفحة ومسار إداري محمي بكوكي موقّع؛ `/login` و`/health` فقط مفتوحان.
- لا تُنشأ أي commit تلقائيًا؛ كل خطوة commit في الخطة تُنفَّذ فقط بطلب صريح من المستخدم.

---

## خريطة الملفات

| الملف | المسؤولية |
|---|---|
| `app/config.py` | قراءة متغيرات البيئة والتحقق منها (`Settings`, `get_settings`) |
| `app/db.py` | محرك SQLAlchemy، `sessionmaker`، `init_db`، dependency `get_session` |
| `app/models.py` | نماذج ORM: `Account`, `Product`, `Order`, `AuditLog` |
| `app/crypto.py` | `encrypt_bytes`, `decrypt_bytes`, `hash_token`, `tokens_match` |
| `app/security.py` | كوكي المدير الموقّع، `require_admin`, `require_api_key`, `is_admin` |
| `app/session_tools.py` | التحقق من ملف `.session` وتحويله إلى `StringSession` |
| `app/code_watcher.py` | تحليل رسائل النظام → أحداث `code` / `login_notification` |
| `app/telethon_manager.py` | إدارة عملاء Telethon: اتصال، تحقق، handlers، فصل |
| `app/realtime.py` | `RealtimeHub` لبث الأحداث عبر WebSocket |
| `app/repository.py` | كل استعلامات القاعدة: تخصيص، أكواد، طلبات، تدقيق، تسوية |
| `app/routes/auth.py` | `/login`, `/logout` |
| `app/routes/admin.py` | رفع الجلسة، فحصها، المراقبة، التنزيل، الطلبات |
| `app/routes/orders.py` | `/api/v1/orders` (إنشاء/قراءة/إلغاء) |
| `app/routes/ws.py` | `/ws` لبث الأحداث |
| `app/sweeper.py` | حلقة التسوية: انتهاء الطلبات، تحرير الوحدات، حذف الأكواد |
| `app/main.py` | إنشاء التطبيق، `lifespan`، `/health`، تركيب الـ routers |
| `app/templates/`, `app/static/` | لوحة عربية RTL + JS للبث |
| `tests/` | وحدات + API + تكامل |
| `render.yaml`, `.python-version`, `.env.example`, `.github/workflows/ci.yml` | النشر وCI |

---

### Task 1: تهيئة المشروع والإعدادات وواجهة الصحة

**Files:**
- Create: `requirements.txt`, `requirements-dev.txt`, `.python-version`, `.gitignore`, `pyproject.toml`
- Create: `app/__init__.py`, `app/config.py`, `app/main.py`
- Create: `tests/conftest.py`, `tests/unit/test_config.py`, `tests/unit/test_health.py`

**Interfaces:**
- Consumes: لا شيء (المهمة الأولى).
- Produces:
  - `app.config.Settings` (frozen dataclass) بالحقول: `database_url`, `api_id`, `api_hash`, `encryption_key`, `admin_password`, `session_secret`, `purchase_api_key`, `stock_size=5`, `order_ttl_seconds=900`, `code_ttl_seconds=900`, `completion_grace_seconds=120`, `sweeper_interval_seconds=30`.
  - `app.config.get_settings() -> Settings` (مُخزّن بـ `lru_cache`).
  - `app.config.ConfigError(RuntimeError)`.
  - `app.main.app` كائن `FastAPI` مع `GET /health` → `{"status": "ok"}`.

- [ ] **Step 1: إنشاء ملفات الاعتماديات**

`requirements.txt`:
```text
telethon==1.46.0
fastapi==0.168.1
sqlalchemy==2.1.10
psycopg[binary]==3.3.10
cryptography==51.0.1
uvicorn[standard]==0.57.0
jinja2==3.1.6
python-multipart==0.0.34
```

`requirements-dev.txt`:
```text
-r requirements.txt
httpx==0.29.0
pytest==9.2.0
ruff==0.17.7
```

`.python-version`:
```text
3.12
```

`.gitignore`:
```text
__pycache__/
*.py[cod]
.venv/
.env
*.session
.pytest_cache/
.ruff_cache/
```

`pyproject.toml`:
```toml
[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["F", "E", "B", "UP", "RUF"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["postgres: يحتاج قاعدة PostgreSQL"]
```

- [ ] **Step 2: كتابة اختبار الإعدادات (فشل أول)**

`tests/unit/test_config.py`:
```python
import base64
import os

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


def test_get_settings_requires_database_url(monkeypatch):
    _env(monkeypatch, DATABASE_URL="")
    with pytest.raises(ConfigError):
        get_settings()


def test_get_settings_rejects_short_encryption_key(monkeypatch):
    _env(monkeypatch, ENCRYPTION_KEY=base64.b64encode(b"short").decode())
    with pytest.raises(ConfigError):
        get_settings()
```

- [ ] **Step 3: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_config.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.config'`

- [ ] **Step 4: تنفيذ `app/config.py`**

```python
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
    )
```

- [ ] **Step 5: كتابة اختبار الصحة وتنفيذ `app/main.py`**

`tests/unit/test_health.py`:
```python
from fastapi.testclient import TestClient

from app.main import app


def test_health_returns_ok():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

`app/main.py` (النسخة الأولى، تُوسَّع في Task 10):
```python
from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="Telethon Session Manager")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

`app/__init__.py` فارغ.

- [ ] **Step 6: تشغيل الاختبارات**

Run: `python -m pytest tests/unit -v`
Expected: PASS (3 اختبارات config + اختبار health)

- [ ] **Step 7: Commit (بطلب صريح من المستخدم فقط)**

```bash
git add requirements.txt requirements-dev.txt .python-version .gitignore pyproject.toml app tests
git commit -m "chore: bootstrap project config and health endpoint"
```

---

### Task 2: التشفير وبصمة التوكن

**Files:**
- Create: `app/crypto.py`
- Create: `tests/unit/test_crypto.py`

**Interfaces:**
- Consumes: `Settings.encryption_key` (Task 1).
- Produces:
  - `encrypt_bytes(key: bytes, plaintext: bytes) -> bytes` (المخرج: `nonce(12) || ciphertext+tag`).
  - `decrypt_bytes(key: bytes, blob: bytes) -> bytes`.
  - `hash_token(token: str) -> bytes` (SHA-256).
  - `tokens_match(token: str, expected_hash: bytes) -> bool` (مقارنة ثابتة الزمن).

- [ ] **Step 1: كتابة الاختبارات (فشل أول)**

`tests/unit/test_crypto.py`:
```python
import pytest
from cryptography.exceptions import InvalidTag

from app.crypto import decrypt_bytes, encrypt_bytes, hash_token, tokens_match

KEY = b"k" * 32


def test_encrypt_decrypt_roundtrip():
    blob = encrypt_bytes(KEY, b"secret-session")
    assert blob != b"secret-session"
    assert decrypt_bytes(KEY, blob) == b"secret-session"


def test_encrypt_uses_unique_nonce():
    first = encrypt_bytes(KEY, b"x")
    second = encrypt_bytes(KEY, b"x")
    assert first[:12] != second[:12]
    assert first[12:] != second[12:]


def test_decrypt_rejects_tampered_ciphertext():
    blob = bytearray(encrypt_bytes(KEY, b"x"))
    blob[-1] ^= 0xFF
    with pytest.raises(InvalidTag):
        decrypt_bytes(KEY, bytes(blob))


def test_decrypt_rejects_wrong_key():
    blob = encrypt_bytes(KEY, b"x")
    with pytest.raises(InvalidTag):
        decrypt_bytes(b"z" * 32, blob)


def test_hash_token_is_stable_and_comparable():
    digest = hash_token("abc")
    assert digest == hash_token("abc")
    assert tokens_match("abc", digest)
    assert not tokens_match("abd", digest)
```

- [ ] **Step 2: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_crypto.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.crypto'`

- [ ] **Step 3: تنفيذ `app/crypto.py`**

```python
from __future__ import annotations

import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12
KEY_SIZE = 32


def encrypt_bytes(key: bytes, plaintext: bytes) -> bytes:
    if len(key) != KEY_SIZE:
        raise ValueError("key must be exactly 32 bytes")
    nonce = os.urandom(NONCE_SIZE)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, None)


def decrypt_bytes(key: bytes, blob: bytes) -> bytes:
    if len(key) != KEY_SIZE:
        raise ValueError("key must be exactly 32 bytes")
    if len(blob) < NONCE_SIZE + 16:
        raise ValueError("ciphertext is too short")
    nonce = blob[:NONCE_SIZE]
    return AESGCM(key).decrypt(nonce, blob[NONCE_SIZE:], None)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def tokens_match(token: str, expected_hash: bytes) -> bool:
    return hmac.compare_digest(hash_token(token), expected_hash)
```

- [ ] **Step 4: تشغيل الاختبارات**

Run: `python -m pytest tests/unit/test_crypto.py -v`
Expected: PASS (5 اختبارات)

- [ ] **Step 5: Commit (بطلب صريح فقط)**

```bash
git add app/crypto.py tests/unit/test_crypto.py
git commit -m "feat: add AES-GCM encryption and token hashing helpers"
```

---

### Task 3: المصادقة (كوكي المدير + مفتاح API)

**Files:**
- Create: `app/security.py`
- Create: `tests/unit/test_security.py`

**Interfaces:**
- Consumes: `get_settings()` (Task 1), `hash_token`/`tokens_match` (Task 2).
- Produces:
  - `ADMIN_COOKIE_NAME = "admin_session"`, `ADMIN_COOKIE_MAX_AGE = 43200`.
  - `sign_admin_cookie(secret: bytes, issued_at: datetime) -> str`.
  - `verify_admin_cookie(secret: bytes, token: str, now: datetime) -> bool`.
  - `is_admin(request: Request) -> bool`.
  - `require_admin(request: Request) -> None` (يرفع `HTTPException(401)`).
  - `require_api_key(x_api_key: str = Header(default="")) -> None` (يرفع `HTTPException(401)`).

- [ ] **Step 1: كتابة الاختبارات (فشل أول)**

`tests/unit/test_security.py`:
```python
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.security import (
    sign_admin_cookie,
    verify_admin_cookie,
    require_api_key,
)

SECRET = b"secret-value"
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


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
```

- [ ] **Step 2: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_security.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.security'`

- [ ] **Step 3: تنفيذ `app/security.py`**

```python
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from datetime import datetime, timezone

from fastapi import Header, HTTPException, Request

from app.config import get_settings

ADMIN_COOKIE_NAME = "admin_session"
ADMIN_COOKIE_MAX_AGE = 12 * 60 * 60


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
    return verify_admin_cookie(settings.session_secret, token, datetime.now(timezone.utc))


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(status_code=401, detail="admin authentication required")


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = get_settings().purchase_api_key
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="invalid api key")
```

- [ ] **Step 4: تشغيل الاختبارات**

Run: `python -m pytest tests/unit/test_security.py -v`
Expected: PASS (5 اختبارات)

- [ ] **Step 5: Commit (بطلب صريح فقط)**

```bash
git add app/security.py tests/unit/test_security.py
git commit -m "feat: add admin cookie and api key authentication"
```

---

### Task 4: نماذج قاعدة البيانات وطبقة الاتصال

**Files:**
- Create: `app/models.py`, `app/db.py`
- Create: `tests/unit/test_models.py`, `tests/conftest.py`

**Interfaces:**
- Consumes: `get_settings()` (Task 1).
- Produces:
  - `app.models.Base` (DeclarativeBase).
  - `app.models.Account` (وحدات المخزون) بالحقول: `id`, `slot_number`, `label`, `telegram_user_id`, `phone`, `username`, `session_encrypted`, `status`, `reserved_until`, `monitoring_enabled`, `twofa_password_encrypted`, `twofa_enabled`, `twofa_removed_at`, `twofa_removed_for_order`, `archived_at`, `metadata_json`, `last_checked_at`, `last_error`, `created_at`, `updated_at`.
  - `app.models.AccountStatus` = `AVAILABLE, RESERVED, SOLD, DISABLED, INVALID, ERROR`.
  - `app.models.Product` (صف واحد: `id`, `name`, `stock_size`, `active`).
  - `app.models.Order` بالحقول: `id`, `account_id`, `assigned_slot`, `order_token_hash`, `status`, `code_encrypted`, `code_nonce` (blob مدمج), `code_expires_at`, `code_received_at`, `login_detected_at`, `client_ref`, `created_at`, `expires_at`, `completed_at`.
  - `app.models.OrderStatus` = `WAITING, CODE_READY, COMPLETED, EXPIRED, CANCELLED`.
  - `app.models.AuditLog` (بدون أسرار).
  - `app.db.init_db() -> None`, `app.db.session_scope()` contextmanager، `app.db.get_session()` dependency، `app.db.get_engine()`.

- [ ] **Step 1: كتابة اختبار النموذج (فشل أول)**

`tests/unit/test_models.py`:
```python
from app.models import Account, AccountStatus, Base, Order, OrderStatus


def test_metadata_contains_expected_tables():
    assert set(Base.metadata.tables) == {"accounts", "products", "orders", "audit_logs"}


def test_account_defaults_to_available():
    account = Account(slot_number=1, session_encrypted=b"x")
    assert account.status == AccountStatus.AVAILABLE
    assert account.monitoring_enabled is True


def test_order_defaults_to_waiting():
    order = Order(assigned_slot=2, order_token_hash=b"h")
    assert order.status == OrderStatus.WAITING
```

- [ ] **Step 2: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_models.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.models'`

- [ ] **Step 3: تنفيذ `app/models.py`**

```python
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AccountStatus(str, enum.Enum):
    AVAILABLE = "available"
    RESERVED = "reserved"
    SOLD = "sold"
    DISABLED = "disabled"
    INVALID = "invalid"
    ERROR = "error"


class OrderStatus(str, enum.Enum):
    WAITING = "waiting"
    CODE_READY = "code_ready"
    COMPLETED = "completed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    slot_number: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[AccountStatus] = mapped_column(
        Enum(AccountStatus, name="account_status"), default=AccountStatus.AVAILABLE, index=True
    )
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    twofa_password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    twofa_pending_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    twofa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    twofa_removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    twofa_removed_for_order: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120))
    stock_size: Mapped[int] = mapped_column(Integer, default=5)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    assigned_slot: Mapped[int] = mapped_column(Integer)
    order_token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status"), default=OrderStatus.WAITING, index=True
    )
    code_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    login_detected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    client_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_orders_status_expires_at", "status", "expires_at"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80), index=True)
    account_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    order_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

- [ ] **Step 4: تنفيذ `app/db.py`**

```python
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(bind=get_engine())


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session
```

- [ ] **Step 5: تشغيل الاختبارات**

Run: `python -m pytest tests/unit/test_models.py -v`
Expected: PASS (3 اختبارات)

- [ ] **Step 6: Commit (بطلب صريح فقط)**

```bash
git add app/models.py app/db.py tests/unit/test_models.py
git commit -m "feat: add sqlalchemy models and database session helpers"
```

### Task 5: أدوات الجلسة، فك حزم ZIP، ومحلل رسائل النظام

**Files:**
- Create: `app/session_tools.py`, `app/bundle.py`, `app/code_watcher.py`
- Create: `tests/fixtures/session_file.py`, `tests/unit/test_session_tools.py`, `tests/unit/test_bundle.py`, `tests/unit/test_code_watcher.py`

**Interfaces:**
- Consumes: `telethon.sessions.SQLiteSession`, `telethon.sessions.StringSession` (Telethon 1.46.0).
- Produces:
  - `app.session_tools.InvalidSessionFile(ValueError)`.
  - `app.session_tools.session_file_to_string(data: bytes) -> str` (يرمي `InvalidSessionFile` عند الفشل).
  - `app.session_tools.MAX_SESSION_BYTES = 5 * 1024 * 1024`.
  - `app.bundle.InvalidBundle(ValueError)`.
  - `app.bundle.AccountBundle` dataclass frozen: `phone: str`, `session_bytes: bytes`, `twofa_password: str`, `twofa_enabled: bool`, `metadata: dict`.
  - `app.bundle.parse_bundle(zip_bytes: bytes) -> list[AccountBundle]` (يرمي `InvalidBundle` عند أي زوج ناقص أو JSON بلا `password`).
  - `app.code_watcher.SYSTEM_CHAT_ID = 777000`.
  - `app.code_watcher.SystemEvent(kind: str, value: str)` dataclass frozen، و`kind` إما `"code"` أو `"login_notification"`.
  - `app.code_watcher.parse_system_message(text: str) -> list[SystemEvent]`.

- [ ] **Step 1: إنشاء helper لملف جلسة صالح في الاختبارات**

`tests/fixtures/session_file.py`:
```python
from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

from telethon.crypto import AuthKey
from telethon.sessions import SQLiteSession


def make_session_file(tmp_path: Path) -> bytes:
    """Build a real Telethon SQLite session file that carries an auth key."""
    path = tmp_path / "fixture.session"
    session = SQLiteSession(str(path))
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(os.urandom(256))
    session.save()
    session.close()
    return path.read_bytes()


def make_bundle_zip(
    session_bytes: bytes, phone: str = "+14788884439", password: str = "s3cret"
) -> bytes:
    """Build a ZIP holding one account as <phone>.session + <phone>.json."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{phone}.session", session_bytes)
        archive.writestr(
            f"{phone}.json",
            json.dumps({"password": password, "twoFA": True}),
        )
    return buffer.getvalue()
```

- [ ] **Step 2: كتابة اختبار `bundle` (فشل أول)**

`tests/unit/test_bundle.py`:
```python
import io
import json
import zipfile

import pytest

from app.bundle import InvalidBundle, parse_bundle
from tests.fixtures.session_file import make_bundle_zip, make_session_file


def test_parses_single_account_bundle(tmp_path):
    data = make_bundle_zip(make_session_file(tmp_path))
    bundles = parse_bundle(data)
    assert len(bundles) == 1
    assert bundles[0].phone == "+14788884439"
    assert bundles[0].twofa_password == "s3cret"
    assert bundles[0].twofa_enabled is True


def test_parses_multiple_accounts_in_one_zip(tmp_path):
    first = make_session_file(tmp_path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("+10000000001.session", first)
        archive.writestr("+10000000001.json", json.dumps({"password": "a1", "twoFA": False}))
        archive.writestr("+10000000002.session", first)
        archive.writestr("+10000000002.json", json.dumps({"password": "a2", "twoFA": True}))
    bundles = parse_bundle(buffer.getvalue())
    assert sorted(b.phone for b in bundles) == ["+10000000001", "+10000000002"]
    assert {b.twofa_password for b in bundles} == {"a1", "a2"}


def test_rejects_missing_json(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("+10000000003.session", make_session_file(tmp_path))
    with pytest.raises(InvalidBundle):
        parse_bundle(buffer.getvalue())


def test_rejects_json_without_password(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("+10000000004.session", make_session_file(tmp_path))
        archive.writestr("+10000000004.json", json.dumps({"twoFA": True}))
    with pytest.raises(InvalidBundle):
        parse_bundle(buffer.getvalue())


def test_rejects_invalid_zip():
    with pytest.raises(InvalidBundle):
        parse_bundle(b"not a zip file")
```

- [ ] **Step 3: كتابة اختبار `session_tools` (فشل أول)**

`tests/unit/test_session_tools.py`:
```python
import pytest

from app.session_tools import InvalidSessionFile, session_file_to_string
from tests.fixtures.session_file import make_session_file


def test_valid_session_file_converts_to_string(tmp_path):
    data = make_session_file(tmp_path)
    string_session = session_file_to_string(data)
    assert string_session.startswith("1")
    assert len(string_session) > 100


def test_non_sqlite_file_is_rejected():
    with pytest.raises(InvalidSessionFile):
        session_file_to_string(b"definitely not sqlite")


def test_empty_file_is_rejected():
    with pytest.raises(InvalidSessionFile):
        session_file_to_string(b"")


def test_oversized_file_is_rejected():
    with pytest.raises(InvalidSessionFile):
        session_file_to_string(b"SQLite format 3\x00" + b"0" * (5 * 1024 * 1024))
```

- [ ] **Step 4: كتابة اختبار `code_watcher` (فشل أول)**

`tests/unit/test_code_watcher.py`:
```python
from app.code_watcher import parse_system_message


def test_parses_login_code():
    events = parse_system_message("Your Telegram code is: 48291")
    assert [e.kind for e in events] == ["code"]
    assert events[0].value == "48291"


def test_parses_arabic_code_message():
    events = parse_system_message("رمز الدخول الخاص بك هو 7391")
    assert any(e.kind == "code" and e.value == "7391" for e in events)


def test_parses_new_login_notification():
    events = parse_system_message("New login for your account from device X")
    assert any(e.kind == "login_notification" for e in events)


def test_parses_arabic_login_notification():
    events = parse_system_message("تم تسجيل دخول جديد إلى حسابك")
    assert any(e.kind == "login_notification" for e in events)


def test_ignores_unrelated_text():
    assert parse_system_message("صباح الخير") == []
    assert parse_system_message("") == []
```

- [ ] **Step 5: تشغيل الاختبارات للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_session_tools.py tests/unit/test_bundle.py tests/unit/test_code_watcher.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.session_tools'`

- [ ] **Step 6: تنفيذ `app/session_tools.py`**

```python
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from telethon.sessions import SQLiteSession, StringSession

SQLITE_MAGIC = b"SQLite format 3\x00"
MAX_SESSION_BYTES = 5 * 1024 * 1024


class InvalidSessionFile(ValueError):
    """Raised when the uploaded file is not a usable Telethon SQLite session."""


def session_file_to_string(data: bytes) -> str:
    if not data:
        raise InvalidSessionFile("empty file")
    if len(data) > MAX_SESSION_BYTES:
        raise InvalidSessionFile("file larger than 5 MB")
    if not data.startswith(SQLITE_MAGIC):
        raise InvalidSessionFile("not a SQLite session file")

    with tempfile.TemporaryDirectory() as tmp_dir:
        path = Path(tmp_dir) / "upload.session"
        path.write_bytes(data)
        try:
            sqlite_session = SQLiteSession(str(path))
        except sqlite3.DatabaseError as exc:
            raise InvalidSessionFile("corrupt SQLite session") from exc
        try:
            string_session = StringSession.save(sqlite_session)
        finally:
            sqlite_session.close()

    if not string_session:
        raise InvalidSessionFile("session has no authorization key")
    return string_session
```

- [ ] **Step 7: تنفيذ `app/bundle.py`**

```python
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field

TWOFA_PASSWORD_KEY = "password"
TWOFA_FLAG_KEY = "twoFA"


class InvalidBundle(ValueError):
    """Raised when an uploaded ZIP is not a valid set of account bundles."""


@dataclass(frozen=True)
class AccountBundle:
    phone: str
    session_bytes: bytes
    twofa_password: str
    twofa_enabled: bool
    metadata: dict = field(default_factory=dict)


def _base_name(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def parse_bundle(zip_bytes: bytes) -> list[AccountBundle]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise InvalidBundle("file is not a valid ZIP archive") from exc

    with archive:
        names = [_base_name(info.filename) for info in archive.infolist() if not info.is_dir()]
        session_files = {name[: -len(".session")] for name in names if name.endswith(".session")}
        json_files = {name[: -len(".json")] for name in names if name.endswith(".json")}

        if not session_files:
            raise InvalidBundle("ZIP contains no .session files")

        missing_json = sorted(session_files - json_files)
        if missing_json:
            raise InvalidBundle(f"missing JSON file for: {', '.join(missing_json)}")
        missing_session = sorted(json_files - session_files)
        if missing_session:
            raise InvalidBundle(f"missing session file for: {', '.join(missing_session)}")

        bundles: list[AccountBundle] = []
        for base in sorted(session_files):
            raw_json = archive.read(f"{base}.json")
            try:
                payload = json.loads(raw_json.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise InvalidBundle(f"invalid JSON file: {base}.json") from exc
            if not isinstance(payload, dict):
                raise InvalidBundle(f"invalid JSON file: {base}.json")

            twofa_password = payload.get(TWOFA_PASSWORD_KEY)
            if not isinstance(twofa_password, str) or not twofa_password.strip():
                raise InvalidBundle(f"missing '{TWOFA_PASSWORD_KEY}' in {base}.json")

            metadata = {key: value for key, value in payload.items() if key != TWOFA_PASSWORD_KEY}
            bundles.append(
                AccountBundle(
                    phone=base,
                    session_bytes=archive.read(f"{base}.session"),
                    twofa_password=twofa_password,
                    twofa_enabled=bool(payload.get(TWOFA_FLAG_KEY, False)),
                    metadata=metadata,
                )
            )

    return bundles
```

- [ ] **Step 8: تنفيذ `app/code_watcher.py`**

```python
from __future__ import annotations

import re
from dataclasses import dataclass

SYSTEM_CHAT_ID = 777000

_CODE_PATTERNS = (
    re.compile(r"(?i)\bcode\D{0,20}?(\d{4,8})\b"),
    re.compile(r"(?i)\b(?:رمز|كود)\s*\D{0,20}?(\d{4,8})\b"),
)
_LOGIN_NOTIFICATION_PATTERNS = (
    re.compile(r"(?i)\b(?:new|another)\s+login\b"),
    re.compile(r"(?i)\blogin\s+attempt\b"),
    re.compile(r"تسجيل\s+دخول\s+جديد"),
)


@dataclass(frozen=True)
class SystemEvent:
    kind: str
    value: str


def parse_system_message(text: str) -> list[SystemEvent]:
    if not text:
        return []

    found: list[SystemEvent] = []

    if any(pattern.search(text) for pattern in _LOGIN_NOTIFICATION_PATTERNS):
        found.append(SystemEvent(kind="login_notification", value=text[:200]))

    for pattern in _CODE_PATTERNS:
        match = pattern.search(text)
        if match:
            found.append(SystemEvent(kind="code", value=match.group(1)))
            break

    return found
```

- [ ] **Step 9: تشغيل الاختبارات**

Run: `python -m pytest tests/unit/test_session_tools.py tests/unit/test_bundle.py tests/unit/test_code_watcher.py -v`
Expected: PASS (14 اختبارًا)

- [ ] **Step 10: Commit (بطلب صريح فقط)**

```bash
git add app/session_tools.py app/bundle.py app/code_watcher.py tests/fixtures tests/unit/test_session_tools.py tests/unit/test_bundle.py tests/unit/test_code_watcher.py
git commit -m "feat: add session conversion, zip bundle parsing and system message parser"
```

---

### Task 6: المستودع (التخصيص العشوائي، الأكواد، الطلبات، التسوية)

**Files:**
- Create: `app/repository.py`
- Create: `tests/conftest.py`, `tests/integration/test_repository.py`

**Interfaces:**
- Consumes: `app.models` (Task 4), `app.crypto` (Task 2).
- Produces (كل الدوال تعمل مع `Session` صريحًا ضمن معاملة):
  - `allocate_account(session: Session, now: datetime) -> Account | None` — اختيار عشوائي بين الوحدات المتاحة مع `FOR UPDATE SKIP LOCKED`، و**حذف كلمة مرور التحقق بخطوتين** من الوحدة المختارة.
  - `create_order(session: Session, account: Account, now: datetime, token_hash: bytes, client_ref: str | None) -> Order`.
  - `release_account(session: Session, account: Account) -> None`.
  - `restore_twofa(session: Session, account: Account, order_id: UUID) -> None` — استعادة كلمة المرور المحذوفة عند فشل الطلب.
  - `mark_account_sold(session: Session, account: Account, now: datetime) -> None` — البيع والأرشفة (`status = sold`, `archived_at = now`).
  - `store_code_for_account(session: Session, account_id: UUID, code: str, now: datetime, key: bytes, ttl_seconds: int) -> Order | None`.
  - `complete_active_order_for_account(session: Session, account_id: UUID, now: datetime, grace_seconds: int) -> Order | None`.
  - `get_order_for_token(session: Session, order_id: UUID, token: str) -> Order`.
  - `expire_stale_orders(session: Session, now: datetime) -> int`.
  - `purge_expired_codes(session: Session, now: datetime) -> int`.
  - `record_audit(session: Session, actor: str, action: str, account_id=None, order_id=None, details=None) -> None`.

- [ ] **Step 1: إعداد `tests/conftest.py` (قاعدة اختيارية + تخطي)**

```python
from __future__ import annotations

import os
import uuid

import pytest

from app.crypto import encrypt_bytes
from app.models import Account, AccountStatus, Base


def _database_url() -> str | None:
    return os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def engine():
    url = _database_url()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured")
    from sqlalchemy import create_engine

    test_engine = create_engine(url, pool_pre_ping=True, future=True)
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield test_engine
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def session(engine):
    from sqlalchemy.orm import sessionmaker

    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = local()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture
def key() -> bytes:
    return b"k" * 32


@pytest.fixture
def account_factory(session, key):
    def _make(slot_number: int = 1, status: AccountStatus = AccountStatus.AVAILABLE) -> Account:
        account = Account(
            id=uuid.uuid4(),
            slot_number=slot_number,
            session_encrypted=encrypt_bytes(key, b"session"),
            status=status,
        )
        session.add(account)
        session.flush()
        return account

    return _make
```

> أثناء التنفيذ، لا تستخدم `get_sessionmaker` في الاختبارات: الـ fixture يبني `sessionmaker` خاصًا على محرك الاختبار حتى لا يلمس القاعدة الإنتاجية.

- [ ] **Step 2: كتابة اختبار المستودع (فشل أول)**

`tests/integration/test_repository.py`:
```python
from datetime import datetime, timedelta, timezone
import uuid

from app.crypto import encrypt_bytes, hash_token
from app.models import AccountStatus, OrderStatus
from app.repository import (
    allocate_account,
    complete_active_order_for_account,
    create_order,
    expire_stale_orders,
    get_order_for_token,
    purge_expired_codes,
    release_account,
    restore_twofa,
    store_code_for_account,
    strip_twofa,
)

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def test_allocate_picks_an_available_account(session, account_factory):
    account_factory(slot_number=1)
    account_factory(slot_number=2)
    session.flush()
    chosen = allocate_account(session, NOW)
    assert chosen is not None
    assert chosen.status == AccountStatus.RESERVED


def test_strip_twofa_removes_password_from_account(session, account_factory, key):
    account = account_factory(slot_number=1)
    account.twofa_password_encrypted = encrypt_bytes(key, b"2fa-secret")
    session.flush()
    order = create_order(session, account, NOW, hash_token("t"), None)
    strip_twofa(session, account, order.id, NOW)
    assert account.twofa_password_encrypted is None
    assert account.twofa_pending_encrypted is not None
    assert account.twofa_removed_for_order == order.id


def test_restore_twofa_returns_password_after_failed_order(session, account_factory, key):
    account = account_factory(slot_number=1)
    account.twofa_password_encrypted = encrypt_bytes(key, b"2fa-secret")
    session.flush()
    order = create_order(session, account, NOW, hash_token("t"), None)
    strip_twofa(session, account, order.id, NOW)
    restore_twofa(session, account, order.id)
    assert account.twofa_password_encrypted is not None
    assert account.twofa_pending_encrypted is None
    assert account.twofa_removed_for_order is None


def test_allocate_returns_none_without_stock(session):
    assert allocate_account(session, NOW) is None


def test_create_order_binds_slot_and_token(session, account_factory, key):
    account = account_factory(slot_number=3)
    token = "secret-token"
    order = create_order(session, account, NOW, hash_token(token), client_ref="buyer-1")
    assert order.assigned_slot == 3
    assert order.status == OrderStatus.WAITING
    assert order.expires_at == NOW + timedelta(minutes=15)


def test_get_order_for_token_rejects_wrong_token(session, account_factory, key):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("right"), None)
    assert get_order_for_token(session, order.id, "right") is not None
    assert get_order_for_token(session, order.id, "wrong") is None


def test_store_code_updates_active_order(session, account_factory, key):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("t"), None)
    updated = store_code_for_account(session, account.id, "48291", NOW, key, 900)
    assert updated is not None
    assert updated.status == OrderStatus.CODE_READY


def test_complete_order_sells_and_archives_account(session, account_factory, key):
    account = account_factory(slot_number=1)
    create_order(session, account, NOW, hash_token("t"), None)
    completed = complete_active_order_for_account(session, account.id, NOW, 120)
    assert completed is not None
    assert completed.status == OrderStatus.COMPLETED
    session.refresh(account)
    assert account.status == AccountStatus.SOLD
    assert account.archived_at is not None
    assert account.twofa_password_encrypted is None


def test_expire_stale_orders_marks_expired_and_restores_twofa(session, account_factory, key):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("t"), None)
    count = expire_stale_orders(session, NOW + timedelta(minutes=16))
    assert count == 1
    session.refresh(order)
    assert order.status == OrderStatus.EXPIRED
    session.refresh(account)
    assert account.status == AccountStatus.AVAILABLE
    assert account.twofa_password_encrypted is not None


def test_expire_stale_orders_completes_when_code_arrived(session, account_factory, key):
    account = account_factory(slot_number=1)
    order = create_order(session, account, NOW, hash_token("t"), None)
    store_code_for_account(session, account.id, "48291", NOW, key, 900)
    expire_stale_orders(session, NOW + timedelta(minutes=16))
    session.refresh(order)
    assert order.status == OrderStatus.COMPLETED
    session.refresh(account)
    assert account.status == AccountStatus.SOLD
    assert account.archived_at is not None


def test_purge_expired_codes_clears_code(session, account_factory, key):
    account = account_factory(slot_number=1)
    create_order(session, account, NOW, hash_token("t"), None)
    store_code_for_account(session, account.id, "11111", NOW, key, 900)
    assert purge_expired_codes(session, NOW + timedelta(minutes=16)) == 1
```

- [ ] **Step 3: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/integration/test_repository.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.repository'` (أو SKIP إن لم تكن `TEST_DATABASE_URL` مضبوطة).

- [ ] **Step 4: تنفيذ `app/repository.py`**

```python
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crypto import encrypt_bytes, tokens_match
from app.config import get_settings
from app.models import Account, AccountStatus, AuditLog, Order, OrderStatus

ACTIVE_ORDER_STATUSES = (OrderStatus.WAITING, OrderStatus.CODE_READY)


def allocate_account(session: Session, now: datetime) -> Account | None:
    stmt = (
        select(Account)
        .where(Account.status == AccountStatus.AVAILABLE)
        .order_by(Account.slot_number)
        .with_for_update(skip_locked=True)
    )
    candidates = list(session.execute(stmt).scalars().all())
    if not candidates:
        return None

    account = random.choice(candidates)
    account.status = AccountStatus.RESERVED
    account.reserved_until = now + timedelta(seconds=get_settings().order_ttl_seconds)
    account.updated_at = now
    session.flush()
    return account


def strip_twofa(session: Session, account: Account, order_id: uuid.UUID, now: datetime) -> None:
    """Remove the 2FA password from the account as soon as it is handed to an order.

    The encrypted blob is moved to `twofa_pending_encrypted` so a failed order can
    restore it, and it is deleted for good once the account is sold.
    """
    account.twofa_pending_encrypted = account.twofa_password_encrypted
    account.twofa_password_encrypted = None
    account.twofa_removed_at = now
    account.twofa_removed_for_order = order_id
    session.flush()


def restore_twofa(session: Session, account: Account, order_id: uuid.UUID) -> None:
    """Restore the 2FA password when the order failed before a code arrived."""
    if account.twofa_removed_for_order != order_id:
        return
    account.twofa_password_encrypted = account.twofa_pending_encrypted
    account.twofa_pending_encrypted = None
    account.twofa_removed_at = None
    account.twofa_removed_for_order = None
    session.flush()


def mark_account_sold(session: Session, account: Account, now: datetime) -> None:
    account.status = AccountStatus.SOLD
    account.archived_at = now
    account.reserved_until = None
    account.twofa_password_encrypted = None
    account.twofa_pending_encrypted = None
    session.flush()


def create_order(
    session: Session,
    account: Account,
    now: datetime,
    token_hash: bytes,
    client_ref: str | None,
) -> Order:
    order = Order(
        id=uuid.uuid4(),
        account_id=account.id,
        assigned_slot=account.slot_number,
        order_token_hash=token_hash,
        status=OrderStatus.WAITING,
        client_ref=client_ref,
        created_at=now,
        expires_at=now + timedelta(seconds=get_settings().order_ttl_seconds),
    )
    session.add(order)
    session.flush()
    return order


def release_account(session: Session, account: Account) -> None:
    account.status = AccountStatus.AVAILABLE
    account.reserved_until = None


def store_code_for_account(
    session: Session,
    account_id: uuid.UUID,
    code: str,
    now: datetime,
    key: bytes,
    ttl_seconds: int,
) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.account_id == account_id, Order.status.in_(ACTIVE_ORDER_STATUSES))
        .order_by(Order.created_at.desc())
        .limit(1)
    )
    order = session.execute(stmt).scalar_one_or_none()
    if order is None:
        return None
    order.code_encrypted = encrypt_bytes(key, code.encode("utf-8"))
    order.code_received_at = now
    order.code_expires_at = now + timedelta(seconds=ttl_seconds)
    order.status = OrderStatus.CODE_READY
    session.flush()
    return order


def complete_active_order_for_account(
    session: Session,
    account_id: uuid.UUID,
    now: datetime,
    grace_seconds: int,
) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.account_id == account_id, Order.status.in_(ACTIVE_ORDER_STATUSES))
        .order_by(Order.created_at.desc())
        .limit(1)
    )
    order = session.execute(stmt).scalar_one_or_none()
    if order is None:
        return None

    order.status = OrderStatus.COMPLETED
    order.login_detected_at = now
    order.completed_at = now
    if order.code_encrypted is not None:
        order.code_expires_at = now + timedelta(seconds=grace_seconds)

    account = session.get(Account, account_id)
    if account is not None:
        mark_account_sold(session, account, now)
    session.flush()
    return order


def get_order_for_token(session: Session, order_id: uuid.UUID, token: str) -> Order | None:
    order = session.get(Order, order_id)
    if order is None:
        return None
    if not tokens_match(token, order.order_token_hash):
        return None
    return order


def expire_stale_orders(session: Session, now: datetime) -> int:
    stmt = select(Order).where(Order.status.in_(ACTIVE_ORDER_STATUSES), Order.expires_at <= now)
    orders = list(session.execute(stmt).scalars().all())
    for order in orders:
        account = session.get(Account, order.account_id)

        if order.code_encrypted is not None:
            # The code already arrived, so the order is fulfilled even though the TTL hit.
            order.status = OrderStatus.COMPLETED
            order.completed_at = now
            if account is not None:
                mark_account_sold(session, account, now)
            continue

        order.status = OrderStatus.EXPIRED
        if account is not None:
            restore_twofa(session, account, order.id)
            if account.status == AccountStatus.RESERVED:
                release_account(session, account)
    session.flush()
    return len(orders)


def purge_expired_codes(session: Session, now: datetime) -> int:
    stmt = select(Order).where(
        Order.code_encrypted.is_not(None),
        Order.code_expires_at.is_not(None),
        Order.code_expires_at <= now,
    )
    orders = list(session.execute(stmt).scalars().all())
    for order in orders:
        order.code_encrypted = None
        order.code_expires_at = None
    session.flush()
    return len(orders)


def record_audit(
    session: Session,
    actor: str,
    action: str,
    account_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    details: str | None = None,
) -> None:
    session.add(
        AuditLog(
            id=uuid.uuid4(),
            actor=actor,
            action=action,
            account_id=account_id,
            order_id=order_id,
            details=details,
        )
    )
    session.flush()
```

- [ ] **Step 5: تشغيل الاختبارات**

Run: `python -m pytest tests/integration/test_repository.py -v`
Expected: PASS (8 اختبارات) مع `TEST_DATABASE_URL` مضبوطة، وإلا SKIP.

- [ ] **Step 6: Commit (بطلب صريح فقط)**

```bash
git add app/repository.py tests/conftest.py tests/integration/test_repository.py
git commit -m "feat: add repository with locked stock allocation and order lifecycle"
```

### Task 7: مدير Telethon ومركز البث اللحظي

**Files:**
- Create: `app/telethon_manager.py`, `app/realtime.py`
- Create: `tests/unit/test_realtime.py`, `tests/unit/test_telethon_manager.py`

**Interfaces:**
- Consumes: `app.code_watcher` (Task 5), `app.config.get_settings()` (Task 1).
- Produces:
  - `app.telethon_manager.SessionInvalid(RuntimeError)`.
  - `app.telethon_manager.SystemEventCallback` type alias: `Callable[[str, int, str, str], Awaitable[None]]` (المعاملات: `account_id`, `slot_number`, `kind`, `value`).
  - `app.telethon_manager.SessionManager(api_id: int, api_hash: str, on_event: SystemEventCallback)` مع:
    - `async start_account(account_id: UUID, slot_number: int, session_string: str) -> None`
    - `async stop_account(account_id: UUID) -> None`
    - `async disconnect_all() -> None`
    - `async check_account(account_id: UUID, session_string: str) -> dict` (يعيد `{"telegram_user_id", "phone", "username", "first_name"}`).
    - `is_running(account_id: UUID) -> bool`
  - `app.realtime.RealtimeHub` مع `connect`, `disconnect`, `broadcast(message: dict) -> None`.

- [ ] **Step 1: كتابة اختبار `realtime` (فشل أول)**

`tests/unit/test_realtime.py`:
```python
import asyncio

from app.realtime import RealtimeHub


class FakeWebSocket:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str] = []
        self.fail = fail

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        if self.fail:
            raise RuntimeError("closed")
        self.sent.append(text)


def test_broadcast_reaches_connected_clients():
    hub = RealtimeHub()
    socket = FakeWebSocket()
    asyncio.run(hub.connect(socket))
    asyncio.run(hub.broadcast({"type": "code", "value": "1"}))
    assert len(socket.sent) == 1
    assert '"type": "code"' in socket.sent[0]


def test_broadcast_drops_dead_socket():
    hub = RealtimeHub()
    good = FakeWebSocket()
    bad = FakeWebSocket(fail=True)
    asyncio.run(hub.connect(good))
    asyncio.run(hub.connect(bad))
    asyncio.run(hub.broadcast({"type": "ping"}))
    assert len(good.sent) == 1
    assert len(hub.connection_count) == 1
```

- [ ] **Step 2: كتابة اختبار `telethon_manager` (فشل أول)**

`tests/unit/test_telethon_manager.py`:
```python
import asyncio
import uuid

import pytest

from app.telethon_manager import SessionInvalid, SessionManager


class FakeClient:
    def __init__(self, session_string: str, api_id: int, api_hash: str) -> None:
        self.session_string = session_string
        self.handlers = []
        self.connected = False
        self.authorized = True

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def is_user_authorized(self) -> bool:
        return self.authorized

    def add_event_handler(self, callback, event) -> None:
        self.handlers.append((callback, event))

    async def get_me(self):
        return type(
            "User",
            (),
            {
                "id": 555,
                "phone": "+10000000000",
                "username": "demo",
                "first_name": "Demo",
            },
        )()


def test_start_account_registers_handler(monkeypatch):
    created = {}

    def factory(session_string, api_id, api_hash):
        client = FakeClient(session_string, api_id, api_hash)
        created["client"] = client
        return client

    monkeypatch.setattr("app.telethon_manager.TelegramClient", factory)

    received = []

    async def on_event(account_id, slot_number, kind, value):
        received.append((kind, value))

    manager = SessionManager(12345, "hash", on_event)
    account_id = uuid.uuid4()
    asyncio.run(manager.start_account(account_id, 1, "1abc"))

    client = created["client"]
    assert client.connected is True
    assert len(client.handlers) == 1
    assert manager.is_running(account_id) is True


def test_start_account_rejects_unauthorized_session(monkeypatch):
    def factory(session_string, api_id, api_hash):
        client = FakeClient(session_string, api_id, api_hash)
        client.authorized = False
        return client

    monkeypatch.setattr("app.telethon_manager.TelegramClient", factory)

    async def on_event(account_id, slot_number, kind, value):
        return None

    manager = SessionManager(12345, "hash", on_event)
    with pytest.raises(SessionInvalid):
        asyncio.run(manager.start_account(uuid.uuid4(), 1, "1abc"))
```

- [ ] **Step 3: تشغيل الاختبارات للتأكد من الفشل**

Run: `python -m pytest tests/unit/test_realtime.py tests/unit/test_telethon_manager.py -v`
Expected: FAIL بـ `ModuleNotFoundError: No module named 'app.realtime'`

- [ ] **Step 4: تنفيذ `app/realtime.py`**

```python
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class RealtimeHub:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict) -> None:
        payload = json.dumps(message, ensure_ascii=False)
        for websocket in list(self._connections):
            try:
                await websocket.send_text(payload)
            except Exception:
                self._connections.discard(websocket)
```

- [ ] **Step 5: تنفيذ `app/telethon_manager.py`**

```python
from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from telethon import TelegramClient, events
from telethon.sessions import StringSession

from app.code_watcher import SYSTEM_CHAT_ID, parse_system_message

logger = logging.getLogger(__name__)

SystemEventCallback = Callable[[uuid.UUID, int, str, str], Awaitable[None]]


class SessionInvalid(RuntimeError):
    """Raised when a stored session can no longer authorize a Telegram client."""


class SessionManager:
    def __init__(self, api_id: int, api_hash: str, on_event: SystemEventCallback) -> None:
        self._api_id = api_id
        self._api_hash = api_hash
        self._on_event = on_event
        self._clients: dict[uuid.UUID, TelegramClient] = {}
        self._lock = asyncio.Lock()

    def is_running(self, account_id: uuid.UUID) -> bool:
        return account_id in self._clients

    async def start_account(
        self, account_id: uuid.UUID, slot_number: int, session_string: str
    ) -> None:
        async with self._lock:
            if account_id in self._clients:
                return

            client = TelegramClient(StringSession(session_string), self._api_id, self._api_hash)
            await client.connect()
            if not await client.is_user_authorized():
                await client.disconnect()
                raise SessionInvalid("stored session is not authorized")

            async def handler(event) -> None:
                text = getattr(event.message, "text", "") or ""
                for parsed in parse_system_message(text):
                    await self._on_event(account_id, slot_number, parsed.kind, parsed.value)

            client.add_event_handler(handler, events.NewMessage(chats=[SYSTEM_CHAT_ID]))
            self._clients[account_id] = client
            logger.info("account slot %s connected", slot_number)

    async def stop_account(self, account_id: uuid.UUID) -> None:
        client = self._clients.pop(account_id, None)
        if client is not None:
            await client.disconnect()

    async def disconnect_all(self) -> None:
        for account_id in list(self._clients):
            await self.stop_account(account_id)

    async def check_account(self, account_id: uuid.UUID, session_string: str) -> dict:
        client = TelegramClient(StringSession(session_string), self._api_id, self._api_hash)
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise SessionInvalid("stored session is not authorized")
            me = await client.get_me()
            return {
                "telegram_user_id": getattr(me, "id", None),
                "phone": getattr(me, "phone", None),
                "username": getattr(me, "username", None),
                "first_name": getattr(me, "first_name", None),
            }
        finally:
            await client.disconnect()
```

- [ ] **Step 6: تشغيل الاختبارات**

Run: `python -m pytest tests/unit/test_realtime.py tests/unit/test_telethon_manager.py -v`
Expected: PASS (5 اختبارات)

- [ ] **Step 7: Commit (بطلب صريح فقط)**

```bash
git add app/telethon_manager.py app/realtime.py tests/unit/test_realtime.py tests/unit/test_telethon_manager.py
git commit -m "feat: add telethon session manager and realtime hub"
```

---

### Task 8: API الطلبات (شراء، استعلام، إلغاء)

**Files:**
- Create: `app/routes/__init__.py`, `app/routes/orders.py`
- Create: `tests/api/test_orders.py`

**Interfaces:**
- Consumes: `app.repository` (Task 6), `app.security.require_api_key` (Task 3), `app.crypto` (Task 2).
- Produces:
  - `POST /api/v1/orders` (ترويسة `X-API-Key`) → `201` بجسم:
    ```json
    {"order_id": "...", "order_token": "...", "assigned_slot": 3, "status": "waiting",
     "created_at": "...", "expires_at": "...", "poll_url": "/api/v1/orders/<id>"}
    ```
    الأخطاء: `401` (مفتاح خاطئ)، `409` (لا يوجد مخزون متاح مع `retry_after`).
  - `GET /api/v1/orders/{order_id}` (ترويسة `X-Order-Token`) → `200` بجسم
    `{"order_id", "assigned_slot", "status", "code"?, "code_expires_at"?, "created_at", "expires_at", "completed_at"?, "login_detected_at"?}`.
    الأخطاء: `404` (غير موجود)، `403` (توكن خاطئ).
  - `POST /api/v1/orders/{order_id}/cancel` (ترويسة `X-Order-Token`) → `200` بحالة الطلب بعد الإلغاء.

- [ ] **Step 1: كتابة اختبارات API (فشل أول)**

`tests/api/test_orders.py`:
```python
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.crypto import hash_token
from app.main import app
from app.models import Account, AccountStatus
from app.repository import create_order, record_audit


@pytest.fixture
def client(engine):
    from sqlalchemy.orm import sessionmaker

    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = local()
    try:
        with TestClient(app) as test_client:
            test_client.db = db
            yield test_client
    finally:
        db.rollback()
        db.close()


def _seed_account(client, slot_number: int = 1) -> Account:
    from app.crypto import encrypt_bytes

    account = Account(
        id=uuid.uuid4(),
        slot_number=slot_number,
        session_encrypted=encrypt_bytes(b"k" * 32, b"session"),
        status=AccountStatus.AVAILABLE,
    )
    client.db.add(account)
    client.db.commit()
    return account


def test_create_order_requires_api_key(client):
    response = client.post("/api/v1/orders")
    assert response.status_code == 401


def test_create_order_allocates_slot(client, monkeypatch):
    monkeypatch.setenv("PURCHASE_API_KEY", "purchase-key")
    from app.config import get_settings

    get_settings.cache_clear()
    _seed_account(client, slot_number=2)
    response = client.post(
        "/api/v1/orders", headers={"X-API-Key": "purchase-key"}, json={"client_ref": "buyer"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["assigned_slot"] == 2
    assert body["status"] == "waiting"
    assert len(body["order_token"]) > 20


def test_create_order_returns_409_without_stock(client, monkeypatch):
    monkeypatch.setenv("PURCHASE_API_KEY", "purchase-key")
    from app.config import get_settings

    get_settings.cache_clear()
    response = client.post("/api/v1/orders", headers={"X-API-Key": "purchase-key"})
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "no_available_account"


def test_get_order_rejects_wrong_token(client, monkeypatch):
    monkeypatch.setenv("PURCHASE_API_KEY", "purchase-key")
    from app.config import get_settings

    get_settings.cache_clear()
    account = _seed_account(client)
    order = create_order(client.db, account, datetime.now(timezone.utc), hash_token("right"), None)
    client.db.commit()

    response = client.get(f"/api/v1/orders/{order.id}", headers={"X-Order-Token": "wrong"})
    assert response.status_code == 403


def test_get_order_returns_status(client, monkeypatch):
    monkeypatch.setenv("PURCHASE_API_KEY", "purchase-key")
    from app.config import get_settings

    get_settings.cache_clear()
    account = _seed_account(client)
    order = create_order(client.db, account, datetime.now(timezone.utc), hash_token("right"), None)
    client.db.commit()

    response = client.get(f"/api/v1/orders/{order.id}", headers={"X-Order-Token": "right"})
    assert response.status_code == 200
    assert response.json()["status"] == "waiting"
```

- [ ] **Step 2: تشغيل الاختبارات للتأكد من الفشل**

Run: `python -m pytest tests/api/test_orders.py -v`
Expected: FAIL بـ `404` أو `ModuleNotFoundError: No module named 'app.routes'`.

- [ ] **Step 3: تنفيذ `app/routes/orders.py`**

```python
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.crypto import decrypt_bytes, hash_token
from app.db import session_scope
from app.models import Account, AccountStatus, Order, OrderStatus
from app.repository import (
    allocate_account,
    create_order,
    get_order_for_token,
    mark_account_sold,
    record_audit,
    release_account,
    restore_twofa,
    strip_twofa,
)
from app.security import require_api_key

router = APIRouter(prefix="/api/v1", tags=["orders"])


class OrderCreate(BaseModel):
    client_ref: str | None = Field(default=None, max_length=120)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize(order: Order, code: str | None) -> dict:
    payload = {
        "order_id": str(order.id),
        "assigned_slot": order.assigned_slot,
        "status": order.status.value,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "expires_at": order.expires_at.isoformat(),
        "completed_at": order.completed_at.isoformat() if order.completed_at else None,
        "login_detected_at": order.login_detected_at.isoformat()
        if order.login_detected_at
        else None,
    }
    if code is not None:
        payload["code"] = code
        payload["code_expires_at"] = (
            order.code_expires_at.isoformat() if order.code_expires_at else None
        )
    return payload


@router.post("/orders", status_code=201)
def create_new_order(
    payload: OrderCreate | None = None, _: None = Depends(require_api_key)
) -> dict:
    settings = get_settings()
    now = _now()
    with session_scope() as session:
        account = allocate_account(session, now)
        if account is None:
            raise HTTPException(
                status_code=409,
                detail={"error": "no_available_account", "retry_after": 30},
            )
        token = secrets.token_urlsafe(32)
        order = create_order(
            session,
            account,
            now,
            hash_token(token),
            payload.client_ref if payload else None,
        )
        strip_twofa(session, account, order.id, now)
        record_audit(session, "api", "order.created", account_id=account.id, order_id=order.id)
        record_audit(
            session, "api", "account.twofa.removed", account_id=account.id, order_id=order.id
        )
        response = {
            "order_id": str(order.id),
            "order_token": token,
            "assigned_slot": order.assigned_slot,
            "status": order.status.value,
            "created_at": now.isoformat(),
            "expires_at": order.expires_at.isoformat(),
            "poll_url": f"/api/v1/orders/{order.id}",
        }
    return response


@router.get("/orders/{order_id}")
def read_order(order_id: uuid.UUID, x_order_token: str = Header(default="")) -> dict:
    settings = get_settings()
    now = _now()
    with session_scope() as session:
        order = get_order_for_token(session, order_id, x_order_token)
        if order is None:
            raise HTTPException(status_code=403, detail="invalid order token")

        if (
            order.status in (OrderStatus.WAITING, OrderStatus.CODE_READY)
            and order.expires_at <= now
        ):
            account = session.get(Account, order.account_id)
            if order.code_encrypted is not None:
                # The code arrived before the TTL, so the order is fulfilled.
                order.status = OrderStatus.COMPLETED
                order.completed_at = now
                if account is not None:
                    mark_account_sold(session, account, now)
            else:
                order.status = OrderStatus.EXPIRED
                if account is not None:
                    restore_twofa(session, account, order.id)
                    if account.status == AccountStatus.RESERVED:
                        release_account(session, account)

        code = None
        if (
            order.code_encrypted is not None
            and order.code_expires_at
            and order.code_expires_at > now
        ):
            code = decrypt_bytes(settings.encryption_key, order.code_encrypted).decode("utf-8")
        elif order.code_encrypted is not None:
            order.code_encrypted = None
            order.code_expires_at = None

        return _serialize(order, code)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: uuid.UUID, x_order_token: str = Header(default="")) -> dict:
    now = _now()
    with session_scope() as session:
        order = get_order_for_token(session, order_id, x_order_token)
        if order is None:
            raise HTTPException(status_code=403, detail="invalid order token")

        if order.status in (OrderStatus.WAITING, OrderStatus.CODE_READY):
            order.status = OrderStatus.CANCELLED
            order.completed_at = now
            order.code_encrypted = None
            order.code_expires_at = None
            account = session.get(Account, order.account_id)
            if account is not None:
                release_account(session, account)
            record_audit(
                session, "api", "order.cancelled", account_id=order.account_id, order_id=order.id
            )

        return _serialize(order, None)
```

- [ ] **Step 4: تركيب الـ router في `app/main.py`**

أضف إلى `app/main.py`:
```python
from app.routes.orders import router as orders_router

app.include_router(orders_router)
```

- [ ] **Step 5: تشغيل الاختبارات**

Run: `python -m pytest tests/api/test_orders.py -v`
Expected: PASS (5 اختبارات) مع `TEST_DATABASE_URL` مضبوطة.

- [ ] **Step 6: Commit (بطلب صريح فقط)**

```bash
git add app/routes app/main.py tests/api/test_orders.py
git commit -m "feat: add order purchase, status and cancel endpoints"
```

### Task 9: المصادقة الإدارية ولوحة التحكم العربية (RTL)

**Files:**
- Create: `app/routes/auth.py`, `app/routes/admin.py`, `app/routes/ws.py`
- Create: `app/templates/base.html`, `app/templates/login.html`, `app/templates/dashboard.html`
- Create: `app/static/app.css`, `app/static/app.js`
- Create: `tests/api/test_admin.py`

**Interfaces:**
- Consumes: `app.security` (Task 3), `app.session_tools` (Task 5), `app.repository` (Task 6), `app.realtime` (Task 7).
- Produces:
  - `GET /login` → صفحة الدخول؛ `POST /login` (form `password`) → كوكي `admin_session` وإعادة توجيه `/admin`؛ `POST /logout` → كوكي محذوف.
  - `GET /admin` → لوحة التحكم (تحويل إلى `/login` عند غياب الكوكي)، وتعرض الوحدات غير المباعة فقط (حالة `sold` مخفية تمامًا).
  - `POST /admin/accounts/upload` (multipart `file` = ZIP + form `label?`) → `201` بجسم `{"created": [{"slot_number": 1, "phone": "+..."}], "count": 1}`؛ خطأ `400` لأي زوج ناقص أو JSON بلا `password`، و`409` عند امتلاء المخزون.
  - `POST /admin/accounts/{id}/check` → `200` بجسم معلومات الحساب.
  - `POST /admin/accounts/{id}/monitor` (json `{"enabled": true|false}`) → `200`.
  - `GET /admin/accounts/{id}/session` → تنزيل `session.txt`.
  - `DELETE /admin/accounts/{id}` → `204`.
  - `GET /admin/orders` → قائمة الطلبات (بدون أكواد؛ الكود يظهر للمدير في اللوحة لحظيًا فقط).
  - `POST /admin/accounts/{id}/release` → تحرير وحدة محجوزة.
  - `WS /ws` → بث `{"type": "code"|"order"|"account", ...}` (يتطلب كوكي المدير).

- [ ] **Step 1: كتابة اختبارات الإدارة (فشل أول)**

`tests/api/test_admin.py`:
```python
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import ADMIN_COOKIE_NAME, sign_admin_cookie


@pytest.fixture
def client(engine):
    from sqlalchemy.orm import sessionmaker

    local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = local()
    try:
        with TestClient(app) as test_client:
            test_client.db = db
            yield test_client
    finally:
        db.rollback()
        db.close()


def _login(client) -> str:
    from app.config import get_settings

    token = sign_admin_cookie(get_settings().session_secret, datetime.now(timezone.utc))
    client.cookies.set(ADMIN_COOKIE_NAME, token)
    return token


def test_admin_page_redirects_without_cookie(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/login"


def test_login_sets_cookie(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    from app.config import get_settings

    get_settings.cache_clear()
    response = client.post("/login", data={"password": "admin-pass"}, follow_redirects=False)
    assert response.status_code in (302, 307)
    assert ADMIN_COOKIE_NAME in response.cookies


def test_login_rejects_wrong_password(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    from app.config import get_settings

    get_settings.cache_clear()
    response = client.post("/login", data={"password": "nope"}, follow_redirects=False)
    assert response.status_code == 401


def test_upload_requires_admin(client):
    response = client.post("/admin/accounts/upload", files={"file": ("bundle.zip", b"x")})
    assert response.status_code == 401


def test_upload_zip_creates_stock_units(client, tmp_path):
    _login(client)
    from tests.fixtures.session_file import make_bundle_zip, make_session_file

    data = make_bundle_zip(make_session_file(tmp_path))
    response = client.post(
        "/admin/accounts/upload",
        files={"file": ("bundle.zip", data, "application/zip")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["count"] == 1
    assert body["created"][0]["phone"] == "+14788884439"
```

- [ ] **Step 2: تشغيل الاختبارات للتأكد من الفشل**

Run: `python -m pytest tests/api/test_admin.py -v`
Expected: FAIL (المسارات غير موجودة).

- [ ] **Step 3: تنفيذ `app/routes/auth.py`**

```python
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.security import ADMIN_COOKIE_MAX_AGE, ADMIN_COOKIE_NAME, sign_admin_cookie

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory="app/templates")


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@router.post("/login")
def login(password: str = Form(default="")):
    settings = get_settings()
    if not password or password != settings.admin_password:
        raise HTTPException(status_code=401, detail="invalid password")
    token = sign_admin_cookie(settings.session_secret, datetime.now(timezone.utc))
    response = RedirectResponse("/admin", status_code=302)
    response.set_cookie(
        ADMIN_COOKIE_NAME,
        token,
        max_age=ADMIN_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=True,
    )
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=302)
    response.delete_cookie(ADMIN_COOKIE_NAME)
    return response
```

- [ ] **Step 4: تنفيذ `app/routes/admin.py`**

```python
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.config import get_settings
from app.crypto import decrypt_bytes, encrypt_bytes
from app.db import session_scope
from app.bundle import InvalidBundle, parse_bundle
from app.models import Account, AccountStatus, Order, OrderStatus
from app.repository import record_audit, release_account
from app.security import require_admin
from app.session_tools import InvalidSessionFile, session_file_to_string

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])
templates = Jinja2Templates(directory="app/templates")


@router.get("", response_class=HTMLResponse)
def dashboard(request: Request):
    with session_scope() as session:
        accounts = list(
            session.execute(
                select(Account)
                .where(Account.status != AccountStatus.SOLD)
                .order_by(Account.slot_number)
            ).scalars()
        )
        orders = list(
            session.execute(select(Order).order_by(Order.created_at.desc()).limit(50)).scalars()
        )
        context = {
            "accounts": accounts,
            "orders": orders,
            "stock_size": get_settings().stock_size,
        }
    response = templates.TemplateResponse(request=request, name="dashboard.html", context=context)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/accounts/upload", status_code=201)
async def upload_account(
    file: UploadFile = File(...),
    label: str | None = Form(default=None),
) -> dict:
    data = await file.read()
    try:
        bundles = parse_bundle(data)
    except InvalidBundle as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = get_settings()
    prepared = []
    for bundle in bundles:
        try:
            string_session = session_file_to_string(bundle.session_bytes)
        except InvalidSessionFile as exc:
            raise HTTPException(status_code=400, detail=f"{bundle.phone}: {exc}") from exc
        prepared.append((bundle, string_session))

    created = []
    with session_scope() as session:
        used = {row for row in session.execute(select(Account.slot_number)).scalars()}
        free_slots = [n for n in range(1, settings.stock_size + 1) if n not in used]
        if len(prepared) > len(free_slots):
            raise HTTPException(status_code=409, detail="stock is full")

        for (bundle, string_session), slot in zip(prepared, free_slots, strict=False):
            account = Account(
                id=uuid.uuid4(),
                slot_number=slot,
                label=label or bundle.phone,
                phone=bundle.phone,
                session_encrypted=encrypt_bytes(
                    settings.encryption_key, string_session.encode("utf-8")
                ),
                twofa_password_encrypted=encrypt_bytes(
                    settings.encryption_key, bundle.twofa_password.encode("utf-8")
                ),
                twofa_enabled=bundle.twofa_enabled,
                metadata_json=json.dumps(bundle.metadata, ensure_ascii=False),
                status=AccountStatus.AVAILABLE,
            )
            session.add(account)
            session.flush()
            record_audit(session, "admin", "account.uploaded", account_id=account.id)
            created.append({"slot_number": slot, "phone": bundle.phone})

    return {"created": created, "count": len(created)}
```

> أثناء التنفيذ، أضف `from fastapi.responses import HTMLResponse` إلى أعلى `app/routes/admin.py`، وأضف إلى `app/main.py`:
> ```python
> from app.routes.admin import router as admin_router
> from app.routes.auth import router as auth_router
>
> app.include_router(auth_router)
> app.include_router(admin_router)
> ```

- [ ] **Step 5: تنفيذ بقية مسارات الإدارة في نفس الملف**

```python
@router.post("/accounts/{account_id}/check")
async def check_account(account_id: uuid.UUID, request: Request) -> dict:
    settings = get_settings()
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        string_session = decrypt_bytes(settings.encryption_key, account.session_encrypted).decode(
            "utf-8"
        )
        manager = request.app.state.session_manager
        try:
            info = await manager.check_account(account.id, string_session)
        except Exception as exc:
            account.status = AccountStatus.INVALID
            account.last_error = type(exc).__name__
            account.last_checked_at = datetime.now(timezone.utc)
            raise HTTPException(status_code=409, detail="session is not valid") from exc
        account.telegram_user_id = info["telegram_user_id"]
        account.phone = info["phone"]
        account.username = info["username"]
        account.status = AccountStatus.AVAILABLE
        account.last_error = None
        account.last_checked_at = datetime.now(timezone.utc)
        return info
```

بقية الدوال في `app/routes/admin.py`:

```python
@router.post("/accounts/{account_id}/monitor")
def set_monitoring(account_id: uuid.UUID, enabled: bool = Form(default=True)) -> dict:
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        account.monitoring_enabled = enabled
        record_audit(session, "admin", "account.monitor.updated", account_id=account.id)
        return {"monitoring_enabled": enabled}


@router.get("/accounts/{account_id}/session")
def download_session(account_id: uuid.UUID) -> PlainTextResponse:
    settings = get_settings()
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        string_session = decrypt_bytes(settings.encryption_key, account.session_encrypted).decode(
            "utf-8"
        )
        record_audit(session, "admin", "account.session.downloaded", account_id=account.id)
    return PlainTextResponse(
        string_session,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="slot-{account.slot_number}.session.txt"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(account_id: uuid.UUID) -> Response:
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        record_audit(session, "admin", "account.deleted", account_id=account.id)
        session.delete(account)
    return Response(status_code=204)


@router.post("/accounts/{account_id}/release")
def release_reserved_account(account_id: uuid.UUID) -> dict:
    with session_scope() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="account not found")
        release_account(session, account)
        record_audit(session, "admin", "account.released", account_id=account.id)
        return {"slot_number": account.slot_number, "status": account.status.value}


@router.get("/orders")
def list_orders() -> dict:
    with session_scope() as session:
        orders = list(
            session.execute(select(Order).order_by(Order.created_at.desc()).limit(50)).scalars()
        )
        return {
            "orders": [
                {
                    "order_id": str(order.id),
                    "assigned_slot": order.assigned_slot,
                    "status": order.status.value,
                    "created_at": order.created_at.isoformat() if order.created_at else None,
                    "expires_at": order.expires_at.isoformat(),
                    "completed_at": order.completed_at.isoformat() if order.completed_at else None,
                }
                for order in orders
            ]
        }
```

- [ ] **Step 6: تنفيذ `app/routes/ws.py`**

```python
from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.security import is_admin

router = APIRouter(tags=["realtime"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if not is_admin(websocket):
        await websocket.close(code=4401)
        return

    hub = websocket.app.state.realtime
    await hub.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(websocket)
```

- [ ] **Step 7: القوالب والملفات الثابتة**

`app/templates/base.html`:
```html
<!doctype html>
<html lang="ar" dir="rtl">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{% block title %}لوحة الجلسات{% endblock %}</title>
    <link rel="stylesheet" href="/static/app.css" />
  </head>
  <body>
    <header class="topbar">
      <h1>نظام جلسات تيليجرام</h1>
      <form method="post" action="/logout"><button type="submit">خروج</button></form>
    </header>
    <main>{% block content %}{% endblock %}</main>
    {% block scripts %}{% endblock %}
  </body>
</html>
```

`app/templates/login.html`:
```html
<!doctype html>
<html lang="ar" dir="rtl">
  <head>
    <meta charset="utf-8" />
    <title>تسجيل الدخول</title>
    <link rel="stylesheet" href="/static/app.css" />
  </head>
  <body class="login-page">
    <form method="post" action="/login" class="card">
      <h2>دخول المدير</h2>
      <input type="password" name="password" placeholder="كلمة المرور" required />
      <button type="submit">دخول</button>
    </form>
  </body>
</html>
```

`app/templates/dashboard.html`:
```html
{% extends "base.html" %}
{% block content %}
<section class="card">
  <h2>المنتج</h2>
  <p>المخزون: {{ stock_size }} وحدات — المتاح الآن: {{ accounts | selectattr("status.value", "equalto", "available") | list | length }}</p>
</section>

<section class="card">
  <h2>رفع حزمة حسابات (ZIP)</h2>
  <form method="post" action="/admin/accounts/upload" enctype="multipart/form-data">
    <input type="file" name="file" accept=".zip" required />
    <input type="text" name="label" placeholder="اسم اختياري" />
    <button type="submit">رفع</button>
  </form>
  <p class="hint">كل حساب داخل الـZIP كزوج: <code>+14788884439.session</code> + <code>+14788884439.json</code> (الحقل <code>password</code> لكلمة مرور التحقق بخطوتين و<code>twoFA</code> للعلم).</p>
</section>

<section class="card">
  <h2>الوحدات</h2>
  <table id="units">
    <thead><tr><th>الرقم</th><th>الحالة</th><th>الهاتف</th><th>آخر فحص</th><th>إجراءات</th></tr></thead>
    <tbody>
    {% for account in accounts %}
      <tr data-slot="{{ account.slot_number }}">
        <td>#{{ account.slot_number }}</td>
        <td class="status">{{ account.status.value }}</td>
        <td>{{ account.phone or "-" }}</td>
        <td>{{ account.last_checked_at or "-" }}</td>
        <td>
          <button data-action="check" data-id="{{ account.id }}">فحص</button>
          <a href="/admin/accounts/{{ account.id }}/session">تنزيل</a>
          <button data-action="release" data-id="{{ account.id }}">تحرير</button>
        </td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
</section>

<section class="card">
  <h2>الطلبات</h2>
  <table id="orders">
    <thead><tr><th>الطلب</th><th>الوحدة</th><th>الحالة</th><th>الكود</th><th>ينتهي</th></tr></thead>
    <tbody>
    {% for order in orders %}
      <tr data-order="{{ order.id }}">
        <td>{{ order.id }}</td>
        <td>#{{ order.assigned_slot }}</td>
        <td class="status">{{ order.status.value }}</td>
        <td class="code">-</td>
        <td>{{ order.expires_at }}</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
</section>

<section class="card">
  <h2>الأكواد الحية</h2>
  <ul id="live-codes"></ul>
</section>
{% endblock %}
{% block scripts %}
<script src="/static/app.js"></script>
{% endblock %}
```

`app/static/app.css`:
```css
:root { color-scheme: dark; }
body { margin: 0; font-family: system-ui, "Segoe UI", sans-serif; background: #0f172a; color: #e2e8f0; }
.topbar { display: flex; justify-content: space-between; align-items: center; padding: 1rem 1.5rem; background: #111c33; }
.card { margin: 1rem; padding: 1rem 1.25rem; background: #16213c; border-radius: 12px; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: .5rem; border-bottom: 1px solid #24314f; text-align: right; }
button, input { padding: .45rem .7rem; border-radius: 8px; border: 1px solid #33415c; background: #1d2a47; color: #e2e8f0; }
.status { font-weight: 600; }
#live-codes { list-style: none; padding: 0; }
#live-codes li { padding: .5rem 0; border-bottom: 1px solid #24314f; }
.login-page { display: grid; place-items: center; min-height: 100vh; }
.login-page .card { width: min(360px, 90vw); display: grid; gap: .75rem; }
```

`app/static/app.js`:
```javascript
const liveCodes = document.getElementById("live-codes");

function connect() {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${window.location.host}/ws`);

  socket.onopen = () => socket.send("ping");

  socket.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "code") {
      const item = document.createElement("li");
      item.textContent = `وحدة #${payload.slot} — الكود: ${payload.code}`;
      liveCodes.prepend(item);
    }
    if (payload.type === "order") {
      const row = document.querySelector(`tr[data-order="${payload.order_id}"]`);
      if (row) {
        row.querySelector(".status").textContent = payload.status;
        if (payload.code) {
          row.querySelector(".code").textContent = payload.code;
        }
      }
    }
  };

  socket.onclose = () => setTimeout(connect, 5000);
}

document.querySelectorAll("button[data-action]").forEach((button) => {
  button.addEventListener("click", async () => {
    const action = button.dataset.action;
    const id = button.dataset.id;
    if (action === "check") {
      await fetch(`/admin/accounts/${id}/check`, { method: "POST" });
      window.location.reload();
    }
    if (action === "release") {
      await fetch(`/admin/accounts/${id}/release`, { method: "POST" });
      window.location.reload();
    }
  });
});

connect();
```

- [ ] **Step 8: تشغيل الاختبارات**

Run: `python -m pytest tests/api/test_admin.py -v`
Expected: PASS (4 اختبارات)

- [ ] **Step 9: Commit (بطلب صريح فقط)**

```bash
git add app/routes app/templates app/static tests/api/test_admin.py
git commit -m "feat: add admin dashboard, session upload and live websocket feed"
```

---

### Task 10: دورة التشغيل (lifespan)، ربط الأحداث، والتسوية الدورية

**Files:**
- Create: `app/sweeper.py`
- Modify: `app/main.py`
- Create: `tests/integration/test_event_flow.py`

**Interfaces:**
- Consumes: `app.repository` (Task 6)، `app.telethon_manager` (Task 7)، `app.realtime` (Task 7)، `app.config` (Task 1).
- Produces:
  - `app.sweeper.run_sweeper_once(now: datetime) -> dict` → `{"closed_orders": int, "purged_codes": int}`.
  - `app.sweeper.sweeper_loop(interval: int) -> None` (حلقة لا نهائية قابلة للإلغاء).
  - `app.main.app` مع `lifespan` ينشئ: `init_db()`، `app.state.realtime`، `app.state.session_manager`، مهمة `sweeper`، ويعيد ربط الحسابات المراقَبة.
  - معالج الأحداث `handle_system_event(account_id, slot_number, kind, value)` الذي: يخزّن الكود في الطلب النشط أو يُكمل الطلب عند إشعار الدخول، ثم يبثّ الحدث.

- [ ] **Step 1: كتابة اختبار تدفق الأحداث (فشل أول)**

`tests/integration/test_event_flow.py`:
```python
import uuid
from datetime import datetime, timezone

from app.crypto import hash_token
from app.models import AccountStatus, OrderStatus
from app.repository import create_order, record_audit


def test_code_event_marks_order_ready(session, account_factory, key, monkeypatch):
    from app.main import app
    import app.main as main_module

    account = account_factory(slot_number=1)
    order = create_order(session, account, datetime.now(timezone.utc), hash_token("t"), None)
    session.commit()

    async def fake_broadcast(message):
        return None

    monkeypatch.setattr(main_module.app.state.realtime, "broadcast", fake_broadcast, raising=False)

    import asyncio

    asyncio.run(
        main_module.handle_system_event(
            account.id,
            1,
            "code",
            "48291",
        )
    )

    session.expire_all()
    refreshed = session.get(type(order), order.id)
    assert refreshed.status == OrderStatus.CODE_READY


def test_login_notification_completes_order(session, account_factory, key, monkeypatch):
    from app.main import app
    import app.main as main_module
    import asyncio

    account = account_factory(slot_number=1)
    order = create_order(session, account, datetime.now(timezone.utc), hash_token("t"), None)
    session.commit()

    async def fake_broadcast(message):
        return None

    monkeypatch.setattr(main_module.app.state.realtime, "broadcast", fake_broadcast, raising=False)

    asyncio.run(main_module.handle_system_event(account.id, 1, "login_notification", "New login"))

    session.expire_all()
    refreshed = session.get(type(order), order.id)
    assert refreshed.status == OrderStatus.COMPLETED
    session.refresh(account)
    assert account.status == AccountStatus.AVAILABLE
```

- [ ] **Step 2: تشغيل الاختبار للتأكد من الفشل**

Run: `python -m pytest tests/integration/test_event_flow.py -v`
Expected: FAIL (`handle_system_event` غير موجودة).

- [ ] **Step 3: تنفيذ `app/sweeper.py`**

```python
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.db import session_scope
from app.repository import expire_stale_orders, purge_expired_codes

logger = logging.getLogger(__name__)


def run_sweeper_once(now: datetime | None = None) -> dict:
    moment = now or datetime.now(timezone.utc)
    with session_scope() as session:
        closed = expire_stale_orders(session, moment)
        purged = purge_expired_codes(session, moment)
    return {"closed_orders": closed, "purged_codes": purged}


async def sweeper_loop(interval: int) -> None:
    while True:
        try:
            await asyncio.to_thread(run_sweeper_once)
        except Exception:
            logger.exception("sweeper iteration failed")
        await asyncio.sleep(interval)
```

- [ ] **Step 4: إعادة كتابة `app/main.py` بالدورة الكاملة**

```python
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import get_settings
from app.crypto import decrypt_bytes
from app.db import init_db, session_scope
from app.models import Account, AccountStatus
from app.realtime import RealtimeHub
from app.repository import complete_active_order_for_account, store_code_for_account
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.orders import router as orders_router
from app.routes.ws import router as ws_router
from app.sweeper import sweeper_loop
from app.telethon_manager import SessionManager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

hub = RealtimeHub()


async def handle_system_event(
    account_id: uuid.UUID, slot_number: int, kind: str, value: str
) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)

    with session_scope() as session:
        if kind == "code":
            order = store_code_for_account(
                session, account_id, value, now, settings.encryption_key, settings.code_ttl_seconds
            )
            if order is not None:
                await hub.broadcast(
                    {
                        "type": "code",
                        "order_id": str(order.id),
                        "slot": slot_number,
                        "code": value,
                        "expires_at": order.code_expires_at.isoformat(),
                    }
                )
        elif kind == "login_notification":
            order = complete_active_order_for_account(
                session, account_id, now, settings.completion_grace_seconds
            )
            if order is not None:
                await hub.broadcast(
                    {
                        "type": "order",
                        "order_id": str(order.id),
                        "slot": slot_number,
                        "status": order.status.value,
                    }
                )


async def _connect_stored_accounts(manager: SessionManager) -> None:
    settings = get_settings()
    with session_scope() as session:
        accounts = list(
            session.execute(
                select(Account).where(
                    Account.status.in_((AccountStatus.AVAILABLE, AccountStatus.RESERVED)),
                    Account.monitoring_enabled.is_(True),
                )
            ).scalars()
        )
        payload = [
            (account.id, account.slot_number, account.session_encrypted) for account in accounts
        ]

    for account_id, slot_number, encrypted in payload:
        try:
            string_session = decrypt_bytes(settings.encryption_key, encrypted).decode("utf-8")
            await manager.start_account(account_id, slot_number, string_session)
        except Exception:
            logger.exception("failed to connect stored account slot %s", slot_number)
            with session_scope() as session:
                account = session.get(Account, account_id)
                if account is not None:
                    account.status = AccountStatus.ERROR
                    account.last_error = "connect_failed"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    manager = SessionManager(settings.api_id, settings.api_hash, handle_system_event)
    app.state.realtime = hub
    app.state.session_manager = manager

    sweeper_task = asyncio.create_task(sweeper_loop(settings.sweeper_interval_seconds))
    await _connect_stored_accounts(manager)
    try:
        yield
    finally:
        sweeper_task.cancel()
        await manager.disconnect_all()


app = FastAPI(title="Telethon Session Manager", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(orders_router)
app.include_router(ws_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

- [ ] **Step 5: تشغيل كل الاختبارات**

Run: `python -m pytest -v`
Expected: PASS لكل الاختبارات (وSKIP لاختبارات Postgres إن لم تُضبط `TEST_DATABASE_URL`).

- [ ] **Step 6: Commit (بطلب صريح فقط)**

```bash
git add app/main.py app/sweeper.py tests/integration/test_event_flow.py
git commit -m "feat: wire application lifespan, event handling and periodic reconciliation"
```

### Task 11: النشر على Render وتهيئة CI

**Files:**
- Create: `render.yaml`, `.env.example`, `.github/workflows/ci.yml`
- Modify: `pyproject.toml` (اختياري: مسار pytest)

**Interfaces:**
- Consumes: `app.main:app` (Task 10)، `get_settings()` (Task 1).
- Produces:
  - `render.yaml` يعرّف خدمة ويب `free` مع `healthCheckPath: /health` و`startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
  - `.env.example` يسرد كل متغيرات البيئة بلا قيم حقيقية.
  - `.github/workflows/ci.yml` يشغّل `ruff check` و`ruff format --check` و`pytest` مع خدمة PostgreSQL.

- [ ] **Step 1: إنشاء `render.yaml`**

```yaml
services:
  - type: web
    name: telegram-session-manager
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    healthCheckPath: /health
    autoDeploy: true
    envVars:
      - key: DATABASE_URL
        sync: false
      - key: API_ID
        sync: false
      - key: API_HASH
        sync: false
      - key: ENCRYPTION_KEY
        sync: false
      - key: ADMIN_PASSWORD
        sync: false
      - key: SESSION_SECRET
        sync: false
      - key: PURCHASE_API_KEY
        sync: false
```

- [ ] **Step 2: إنشاء `.env.example`**

```text
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/DBNAME
API_ID=123456
API_HASH=0123456789abcdef0123456789abcdef
ENCRYPTION_KEY=base64-encoded-32-bytes
ADMIN_PASSWORD=change-me
SESSION_SECRET=change-me-too
PURCHASE_API_KEY=change-me-as-well
```

- [ ] **Step 3: إنشاء CI**

`.github/workflows/ci.yml`:
```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_USER: postgres
          POSTGRES_PASSWORD: postgres
          POSTGRES_DB: telegram_sessions_test
        ports:
          - "5432:5432"
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    env:
      TEST_DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/telegram_sessions_test
      DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/telegram_sessions_test
      API_ID: "12345"
      API_HASH: "0123456789abcdef0123456789abcdef"
      ENCRYPTION_KEY: "a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s="
      ADMIN_PASSWORD: "admin-pass"
      SESSION_SECRET: "session-secret"
      PURCHASE_API_KEY: "purchase-key"
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version-file: .python-version
      - name: Install dependencies
        run: pip install -r requirements-dev.txt
      - name: Lint
        run: ruff check .
      - name: Format check
        run: ruff format --check .
      - name: Tests
        run: python -m pytest -v
```

> قيمة `ENCRYPTION_KEY` في CI يجب أن تكون base64 صالحًا لـ 32 بايت. ولّد قيمة صحيحة بالأمر:
> ```bash
> python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"
> ```
> ثم ضع الناتج مكان `a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s=` قبل أول تشغيل.

- [ ] **Step 4: التحقق المحلي من ال lint والاختبارات**

Run: `ruff check . && ruff format --check . && python -m pytest -v`
Expected: `All checks passed` + كل الاختبارات PASS.

- [ ] **Step 5: Commit (بطلب صريح فقط)**

```bash
git add render.yaml .env.example .github/workflows/ci.yml
git commit -m "chore: add render blueprint, env template and CI workflow"
```

---

### Task 12: التحقق النهائي التشغيلي والأمان

**Files:**
- Modify: `app/routes/admin.py` (إضافة `Cache-Control: no-store` للردود الحساسة إن لزم)
- Create: `docs/superpowers/verification/2026-12-15-session-manager-checklist.md`

**Interfaces:**
- Consumes: كل المهام السابقة.
- Produces: قائمة تحقق نهائية موثّقة، ونتيجة اختبار تشغيل محلي على Render/Neon.

- [ ] **Step 1: فحص عدم تسرّب الأسرار**

Run:
```bash
python - <<'PY'
import pathlib
patterns = ("API_HASH=", "ENCRYPTION_KEY=", "PURCHASE_API_KEY=", "ADMIN_PASSWORD=")
bad = []
for path in pathlib.Path("app").rglob("*.py"):
    text = path.read_text(encoding="utf-8")
    for pattern in patterns:
        if pattern in text:
            bad.append(f"{path}: {pattern}")
print("\n".join(bad) if bad else "no secret literals in app/")
PY
```
Expected: `no secret literals in app/`

- [ ] **Step 2: التأكد من عدم طباعة الأسرار في الـ logs**

Run: `python -c "import pathlib;print([str(p) for p in pathlib.Path('app').rglob('*.py') if 'logger.info' in p.read_text(encoding='utf-8')])"`
Expected: لا يوجد سطر يطبع `session`, `code`, `token` — راجع كل موضع يدويًا.

- [ ] **Step 3: اختبار تدفق كامل محليًا**

شغّل التطبيق محليًا:
```bash
export DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/telegram_sessions_test"
export API_ID="12345"
export API_HASH="0123456789abcdef0123456789abcdef"
export ENCRYPTION_KEY="$(python -c 'import base64,os;print(base64.b64encode(os.urandom(32)).decode())')"
export ADMIN_PASSWORD="admin-pass"
export SESSION_SECRET="session-secret"
export PURCHASE_API_KEY="purchase-key"
uvicorn app.main:app --reload
```
ثم بالترتيب:
1. `curl -i http://127.0.0.1:8000/health` → `200 {"status":"ok"}`.
2. `curl -i -X POST http://127.0.0.1:8000/login -d "password=admin-pass"` → `302` وكوكي `admin_session`.
3. `curl -i -X POST http://127.0.0.1:8000/api/v1/orders -H "X-API-Key: purchase-key"` → `201` مع `assigned_slot` و`order_token`.
4. `curl -i http://127.0.0.1:8000/api/v1/orders/<order_id> -H "X-Order-Token: <token>"` → `200` بحالة `waiting`.
5. `curl -i http://127.0.0.1:8000/api/v1/orders/<order_id> -H "X-Order-Token: wrong"` → `403`.
6. رفع حزمة ZIP عبر `/admin/accounts/upload` بكوكي المدير → `201` مع `count` و`created` (رقم الوحدة والهاتف لكل حساب).
7. فتح `/admin` في المتصفح → تعرض اللوحة المنتج والوحدات، وWebSocket يعمل.

- [ ] **Step 4: كتابة قائمة التحقق**

`docs/superpowers/verification/2026-12-15-session-manager-checklist.md` تحتوي:
- نتيجة كل أمر من الخطوة 3 (حالة HTTP فقط).
- تأكيد: كود واحد يُعرض داخل الطلب عند وصوله، والطلب يُكمل عند إشعار الدخول، والوحدة تصبح `sold` ومؤرشفة.
- تأكيد: عند تخصيص الحساب تُحذف كلمة مرور التحقق بخطوتين من نسخته المخزّنة، وتُستعاد عند فشل الطلب.
- تأكيد: انتهاء المهلة مع وجود كود ⇒ الطلب `completed`؛ ودون كود ⇒ `expired` والوحدة تعود `available` بكلمة المرور المستعادة.
- تأكيد: لا يظهر أي كود أو جلسة أو توكن أو كلمة مرور تحقق في سجلات Render.
- القيود المعروفة: تأخر الأكواد أثناء نوم الخدمة المجانية (15 دقيقة خمول).

- [ ] **Step 5: Commit (بطلب صريح فقط)**

```bash
git add docs/superpowers/verification app/routes/admin.py
git commit -m "docs: add final verification checklist for session manager"
```

---

## Self-Review (نتائج فحص الخطة مقابل المواصفة)

| بند المواصفة | المهمة التي تنفّذه |
|---|---|
| رفع `.session` وتحويله إلى `StringSession` مشفّر | Task 5 + Task 9 |
| رفع حزمة ZIP بعدة حسابات (`.session` + `.json`) | Task 5 (`app/bundle.py`) + Task 9 (`/admin/accounts/upload`) |
| تخزين كلمة مرور التحقق بخطوتين مشفّرة | Task 2 + Task 4 (`twofa_password_encrypted`) + Task 9 |
| حذف كلمة المرور عند تخصيص الحساب | Task 6 (`strip_twofa`) + Task 8 (بعد `create_order`) |
| استعادة كلمة المرور عند فشل الطلب | Task 6 (`restore_twofa`) + Task 8 + Task 10 (sweeper) |
| بيع وأرشفة الحساب بعد اكتمال الطلب | Task 4 (`AccountStatus.SOLD`) + Task 6 (`mark_account_sold`) |
| انتهاء المهلة مع وجود كود ⇒ `completed` | Task 6 (`expire_stale_orders`) + Task 8 (`read_order`) |
| التحقق من صلاحية الجلسة وعرض الحساب | Task 7 (`check_account`) + Task 9 |
| أرشفة وتنزيل الجلسة | Task 9 (`/admin/accounts/{id}/session` → `session.txt`) |
| منتج واحد + مخزون 5 وحدات | Task 4 (`Product`, `stock_size`) + Task 9 (بطاقة المنتج) |
| تخصيص عشوائي عند كل طلب | Task 6 (`allocate_account`) + Task 8 |
| `FOR UPDATE SKIP LOCKED` لمنع التعارض | Task 6 |
| مهلة الطلب 15 دقيقة | Task 1 (`order_ttl_seconds=900`) + Task 6 + Task 10 (sweeper) |
| تخزين الكود مشفّرًا مع TTL | Task 2 + Task 6 (`store_code_for_account`) |
| إتمام الطلب عند إشعار «تسجيل دخول جديد» | Task 5 (تحليل) + Task 10 (`complete_active_order_for_account`) |
| اختيار عشوائي للوحدة | Task 6 |
| بث الأكواد لحظيًا للوحة | Task 7 (`RealtimeHub`) + Task 9 (`/ws`) + Task 10 (`handle_system_event`) |
| تسجيل التدقيق بدون أسرار | Task 6 (`record_audit`) |
| مصادقة مدير واحد + كوكي موقّع | Task 3 + Task 9 |
| مصادقة المشترين بـ `X-API-Key` + `X-Order-Token` | Task 3 + Task 8 |
| تخزين خارجي (Postgres) لا ملفات على Render | Task 4 + Task 11 |
| نشر على Render مجاني | Task 11 |
| اختبارات وحدات/API/تكامل + CI | Tasks 2, 3, 4, 5, 6, 7, 8, 9, 10 + Task 11 |
| معالجة الأخطاء (ملف تالف، جلسة منتهية، تعارض، نفاد المخزون) | Task 5, Task 6, Task 8, Task 10 |

**فحصPlaceholders:** لا توجد `TBD` أو `TODO` أو خطوات "أضف معالجة الأخطاء" بلا كود؛ كل ملف مذكور في الخطة مع محتواه الكامل.

**فحص تطابق الأنواع:** `allocate_account` تعيد `Account | None` وتُستخدم في `create_new_order`؛ `create_order` تطلب `token_hash: bytes` وتخزّن `Order.order_token_hash`؛ `get_order_for_token` تقارن عبر `tokens_match`؛ `store_code_for_account` و`complete_active_order_for_account` تُعيدان `Order | None` وتُستخدمان في `handle_system_event`؛ `RealtimeHub.broadcast` تأخذ `dict` وتُستدعى بـ `await`؛ `SessionManager.start_account` تأخذ `account_id: UUID, slot_number: int, session_string: str`.

---

## Execution Handoff

الخطة محفوظة في `docs/superpowers/plans/2026-12-15-telethon-session-manager.md`، والمواصفة في `docs/superpowers/specs/2026-12-15-telethon-session-manager-design.md`.

طريقتان للتنفيذ:

1. **Subagent-Driven (موصى به)** — وكلاء جدد لكل مهمة مع مراجعة بين المهام.
2. **Inline Execution** — تنفيذ المهام في هذه الجلسة على دفعات مع نقاط تحقق.

اختر الطريق قبل البدء.

