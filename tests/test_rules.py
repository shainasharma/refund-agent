from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.rules import evaluate_eligibility
from app.schemas import Order


NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)


def _order(**overrides) -> Order:
    data = {
        "order_id": "ORD-1",
        "customer_id": "cust-1",
        "total": Decimal("49.00"),
        "status": "delivered",
        "delivered_at": (NOW - timedelta(days=3)).isoformat(),
    }
    data.update(overrides)
    return Order(**data)


def test_auto_approves_at_one_hundred_dollars():
    decision = evaluate_eligibility(_order(total=Decimal("100.00")), "cust-1", None, NOW)
    assert decision.eligible is True
    assert decision.requires_approval is False
    assert decision.amount == Decimal("100.00")


def test_requires_human_approval_above_one_hundred():
    decision = evaluate_eligibility(_order(total=Decimal("100.01")), "cust-1", None, NOW)
    assert decision.eligible is True
    assert decision.requires_approval is True
    assert decision.amount == Decimal("100.01")


def test_requested_amount_cannot_exceed_order_total():
    decision = evaluate_eligibility(_order(), "cust-1", Decimal("50.00"), NOW)
    assert decision.reason == "amount_exceeds_order"
    assert decision.eligible is False


def test_uses_order_total_when_amount_is_omitted():
    decision = evaluate_eligibility(_order(), "cust-1", None, NOW)
    assert decision.amount == Decimal("49.00")


def test_rejects_non_positive_amount():
    decision = evaluate_eligibility(_order(), "cust-1", Decimal("0"), NOW)
    assert decision.reason == "invalid_amount"


def test_customer_must_own_the_order():
    decision = evaluate_eligibility(_order(), "cust-9", None, NOW)
    assert decision.reason == "customer_mismatch"


def test_missing_order():
    decision = evaluate_eligibility(None, "cust-1", None, NOW)
    assert decision.reason == "order_not_found"


def test_return_window_is_inclusive_at_thirty_days():
    delivered = (NOW - timedelta(days=30)).isoformat()
    decision = evaluate_eligibility(_order(delivered_at=delivered), "cust-1", None, NOW)
    assert decision.eligible is True


def test_return_window_closes_after_thirty_days():
    delivered = (NOW - timedelta(days=30, seconds=1)).isoformat()
    decision = evaluate_eligibility(_order(delivered_at=delivered), "cust-1", None, NOW)
    assert decision.reason == "outside_return_window"


def test_status_rules():
    assert evaluate_eligibility(_order(status="cancelled", delivered_at=None), "cust-1", None, NOW).reason == "order_not_delivered"
    assert evaluate_eligibility(_order(status="shipped", delivered_at=None), "cust-1", None, NOW).reason == "order_not_delivered"
    assert evaluate_eligibility(_order(status="refunded"), "cust-1", None, NOW).reason == "already_refunded"
