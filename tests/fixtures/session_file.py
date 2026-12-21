from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

from telethon.crypto import AuthKey
from telethon.sessions import SQLiteSession, StringSession


def make_session_file(tmp_path: Path) -> bytes:
    """Build a real Telethon SQLite session file that carries an auth key."""
    path = tmp_path / "fixture.session"
    session = SQLiteSession(str(path))
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(os.urandom(256))
    session.save()
    session.close()
    return path.read_bytes()


def make_session_string(tmp_path: Path) -> str:
    """Build a valid StringSession value carrying an auth key."""
    path = tmp_path / "string.session"
    session = SQLiteSession(str(path))
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(os.urandom(256))
    session.save()
    string_session = StringSession.save(session)
    session.close()
    return string_session


def make_bundle_zip(
    session_bytes: bytes, phone: str = "+14788884439", password: str = "s3cret"
) -> bytes:
    """Build a ZIP holding one account as <phone>.session + <phone>.json."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{phone}.session", session_bytes)
        archive.writestr(f"{phone}.json", json.dumps({"password": password, "twoFA": True}))
    return buffer.getvalue()
