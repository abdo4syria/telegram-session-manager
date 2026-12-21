from pathlib import Path


APP_DIR = Path(__file__).resolve().parents[2] / "app"


def test_live_code_is_rendered_in_order_code_column():
    script = (APP_DIR / "static" / "app.js").read_text(encoding="utf-8")
    template = (APP_DIR / "templates" / "dashboard.html").read_text(encoding="utf-8")

    assert 'row.querySelector(".code").textContent = payload.code' in script
    assert "live-codes" not in script
    assert 'id="live-codes"' not in template
    assert "<th>الكود</th>" in template
