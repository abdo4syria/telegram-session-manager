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
