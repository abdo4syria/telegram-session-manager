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
