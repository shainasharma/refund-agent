"""API and workflow models."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

WorkflowStatus = Literal[
    "received",
    "needs_info",
    "denied",
    "pending_approval",
    "refunded",
    "rejected",
    "error",
]

OrderStatus = Literal["delivered", "shipped", "cancelled", "refunded"]


class RefundRequestIn(BaseModel):
    customer_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: str = Field(min_length=1, max_length=2000)


class ApproveIn(BaseModel):
    approver: str = Field(default="human", min_length=1, max_length=64)


class RejectIn(BaseModel):
    approver: str = Field(default="human", min_length=1, max_length=64)
    reason: str = Field(default="rejected_by_reviewer", min_length=1, max_length=300)


class Intent(BaseModel):
    intent: Literal["refund", "other"]
    order_id: str | None = None
    reason: str | None = None
    amount: Decimal | None = None


class Order(BaseModel):
    order_id: str
    customer_id: str
    total: Decimal
    status: OrderStatus
    delivered_at: str | None = None


class EligibilityDecision(BaseModel):
    eligible: bool
    requires_approval: bool
    amount: Decimal
    reason: str


class WorkflowView(BaseModel):
    id: str
    customer_id: str
    status: WorkflowStatus
    message: str
    detail: str
    intent: Intent | None = None
    decision: EligibilityDecision | None = None
    refund_id: str | None = None
    created_at: str
    updated_at: str


class AuditEntry(BaseModel):
    id: int
    workflow_id: str
    event: str
    payload: dict
    created_at: str
