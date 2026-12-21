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
