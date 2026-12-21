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
