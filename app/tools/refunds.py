"""Refund processing tool. Persistence enforces one refund per workflow and per order."""

from decimal import Decimal

from app.db import Database
from app.errors import RefundError

__all__ = ["RefundError", "RefundTool"]


class RefundTool:
    def __init__(self, db: Database) -> None:
        self.db = db

    def process(self, workflow_id: str, order_id: str, amount: Decimal) -> str:
        return self.db.create_refund(workflow_id, order_id, amount)
