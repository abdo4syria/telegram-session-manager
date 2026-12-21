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
