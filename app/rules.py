"""Deterministic refund eligibility. The LLM does not decide these outcomes."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.schemas import EligibilityDecision, Order

APPROVAL_THRESHOLD = Decimal("100.00")
RETURN_WINDOW = timedelta(days=30)
_CENTS = Decimal("0.01")

_EXPLANATIONS = {
    "order_not_found": "No order matched that id.",
    "customer_mismatch": "This order belongs to a different customer.",
    "already_refunded": "This order was already refunded.",
    "order_not_delivered": "Only delivered orders can be refunded.",
    "outside_return_window": "The 30-day return window has passed.",
    "invalid_amount": "The refund amount must be greater than zero.",
    "amount_exceeds_order": "The refund amount is higher than the order total.",
    "order_already_refunded": "This order was already refunded.",
    "eligible": "The order is eligible for a refund.",
}


def explain(decision: EligibilityDecision) -> str:
    return _EXPLANATIONS.get(decision.reason, decision.reason)


def money(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


def evaluate_eligibility(
    order: Order | None,
    customer_id: str,
    requested_amount: Decimal | None,
    now: datetime,
) -> EligibilityDecision:
    if order is None:
        return _deny("order_not_found")
    if order.customer_id != customer_id:
        return _deny("customer_mismatch")
    if order.status == "refunded":
        return _deny("already_refunded")
    if order.status != "delivered":
        return _deny("order_not_delivered")

    delivered_at = _parse_time(order.delivered_at)
    if delivered_at is None or now - delivered_at > RETURN_WINDOW:
        return _deny("outside_return_window")

    amount = money(order.total if requested_amount is None else requested_amount)
    if amount <= 0:
        return _deny("invalid_amount")
    if amount > order.total:
        return _deny("amount_exceeds_order")

    return EligibilityDecision(
        eligible=True,
        requires_approval=amount > APPROVAL_THRESHOLD,
        amount=amount,
        reason="eligible",
    )


def _deny(reason: str) -> EligibilityDecision:
    return EligibilityDecision(
        eligible=False,
        requires_approval=False,
        amount=Decimal("0.00"),
        reason=reason,
    )


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed
