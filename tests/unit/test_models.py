from app.models import Account, AccountStatus, Base, Order, OrderStatus


def test_metadata_contains_expected_tables():
    assert set(Base.metadata.tables) == {
        "tsm_accounts",
        "tsm_products",
        "tsm_orders",
        "tsm_audit_logs",
    }


def test_account_column_defaults():
    assert Account.__table__.c.status.default.arg is AccountStatus.AVAILABLE
    assert Account.__table__.c.monitoring_enabled.default.arg is True
    assert Account.__table__.c.twofa_enabled.default.arg is False


def test_account_has_sold_state():
    assert AccountStatus.SOLD.value == "sold"


def test_order_column_defaults():
    assert Order.__table__.c.status.default.arg is OrderStatus.WAITING
