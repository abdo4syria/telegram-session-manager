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
