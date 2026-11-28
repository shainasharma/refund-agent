"""Fixed catalog used as the order-lookup tool."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import cast

from app.schemas import Order, OrderStatus

# delivered_days_ago is relative to the workflow clock so tests stay stable.
_CATALOG: dict[str, tuple[str, Decimal, str, int | None]] = {
    "ORD-1001": ("cust-1", Decimal("49.00"), "delivered", 3),
    "ORD-1002": ("cust-1", Decimal("180.00"), "delivered", 2),
    "ORD-1003": ("cust-2", Decimal("25.00"), "delivered", 1),
    "ORD-1004": ("cust-1", Decimal("60.00"), "delivered", 45),
    "ORD-1005": ("cust-1", Decimal("30.00"), "cancelled", None),
    "ORD-1006": ("cust-1", Decimal("40.00"), "refunded", 4),
    "ORD-1007": ("cust-1", Decimal("75.00"), "shipped", None),
    "ORD-1008": ("cust-1", Decimal("100.00"), "delivered", 6),
}


class OrderLookup:
    def lookup(self, order_id: str, now: datetime) -> Order | None:
        seed = _CATALOG.get(order_id.upper())
        if seed is None:
            return None
        customer_id, total, status, days_ago = seed
        delivered_at = None
        if days_ago is not None:
            delivered_at = (now - timedelta(days=days_ago)).isoformat()
        return Order(
            order_id=order_id.upper(),
            customer_id=customer_id,
            total=total,
            status=cast(OrderStatus, status),
            delivered_at=delivered_at,
        )
