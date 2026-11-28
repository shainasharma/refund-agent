"""Workflow orchestration: intent, eligibility, approval, and refund issuance."""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal

from app.db import Database
from app.errors import RefundError
from app.llm import IntentExtractor
from app.rules import evaluate_eligibility, explain
from app.schemas import EligibilityDecision, Intent, WorkflowView
from app.tools.orders import OrderLookup
from app.tools.refunds import RefundTool

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


class WorkflowNotFound(Exception):
    pass


class InvalidTransition(Exception):
    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(status)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Orchestrator:
    def __init__(
        self,
        db: Database,
        extractor: IntentExtractor,
        orders: OrderLookup,
        refunds: RefundTool,
        clock: Clock = utc_now,
    ) -> None:
        self.db = db
        self.extractor = extractor
        self.orders = orders
        self.refunds = refunds
        self.clock = clock

    def submit(self, customer_id: str, message: str, idempotency_key: str) -> WorkflowView:
        existing = self.db.get_by_idempotency(customer_id, idempotency_key)
        if existing:
            return self._replay(existing)

        workflow_id = "wf_" + uuid.uuid4().hex[:12]
        created = self.db.create_workflow(
            workflow_id=workflow_id,
            customer_id=customer_id,
            idempotency_key=idempotency_key,
            message=message,
            detail="Request received.",
        )
        if not created:
            raced = self.db.get_by_idempotency(customer_id, idempotency_key)
            if raced is None:
                raise RuntimeError("idempotency key conflict could not be loaded")
            return self._replay(raced)

        self.db.add_audit(workflow_id, "workflow_created", {"customer_id": customer_id})
        try:
            intent = self.extractor.extract(message)
        except Exception:
            logger.exception("intent extraction failed for %s", workflow_id)
            return self._save(
                workflow_id,
                status="error",
                detail="Intent extraction failed. No refund was issued.",
                audit_event="intent_failed",
                audit_payload={"error": "intent_extraction_failed"},
            )

        self.db.add_audit(workflow_id, "intent_extracted", _json(intent))
        if intent.intent != "refund":
            return self._save(
                workflow_id,
                status="needs_info",
                detail="This message is not a refund request.",
                intent=intent,
            )
        if not intent.order_id:
            return self._save(
                workflow_id,
                status="needs_info",
                detail="A refund request must include an order id.",
                intent=intent,
            )

        decision = self._decide(customer_id, intent)
        self.db.add_audit(workflow_id, "eligibility_decided", _json(decision))
        if not decision.eligible:
            return self._save(
                workflow_id,
                status="denied",
                detail=explain(decision),
                intent=intent,
                decision=decision,
            )
        if decision.requires_approval:
            return self._save(
                workflow_id,
                status="pending_approval",
                detail=f"Refund of {decision.amount:.2f} USD is waiting for human approval.",
                intent=intent,
                decision=decision,
            )
        return self._issue(workflow_id, intent, decision)

    def approve(self, workflow_id: str, approver: str) -> WorkflowView:
        row = self._require(workflow_id)
        if row["status"] != "pending_approval":
            self.db.add_audit(
                workflow_id,
                "invalid_transition",
                {"action": "approve", "status": row["status"]},
            )
            raise InvalidTransition(row["status"])

        intent = Intent.model_validate_json(row["intent_json"])
        decision = self._decide(row["customer_id"], intent)
        if not decision.eligible:
            self.db.add_audit(workflow_id, "approval_blocked", _json(decision))
            return self._save(
                workflow_id,
                status="denied",
                detail=explain(decision),
                decision=decision,
            )
        self.db.add_audit(workflow_id, "approval_granted", {"approver": approver})
        return self._issue(workflow_id, intent, decision)

    def reject(self, workflow_id: str, approver: str, reason: str) -> WorkflowView:
        row = self._require(workflow_id)
        if row["status"] != "pending_approval":
            self.db.add_audit(
                workflow_id,
                "invalid_transition",
                {"action": "reject", "status": row["status"]},
            )
            raise InvalidTransition(row["status"])
        self.db.add_audit(
            workflow_id,
            "approval_rejected",
            {"approver": approver, "reason": reason},
        )
        return self._save(
            workflow_id,
            status="rejected",
            detail=f"Refund was rejected by {approver}: {reason}",
        )

    def get(self, workflow_id: str) -> WorkflowView:
        return to_view(self._require(workflow_id))

    def audit(self, workflow_id: str) -> list[dict]:
        self._require(workflow_id)
        return self.db.list_audit(workflow_id)

    def _decide(self, customer_id: str, intent: Intent) -> EligibilityDecision:
        now = self.clock()
        order = self.orders.lookup(intent.order_id or "", now)
        return evaluate_eligibility(order, customer_id, intent.amount, now)

    def _issue(self, workflow_id: str, intent: Intent, decision: EligibilityDecision) -> WorkflowView:
        try:
            refund_id = self.refunds.process(workflow_id, intent.order_id or "", decision.amount)
        except RefundError as exc:
            blocked = EligibilityDecision(
                eligible=False,
                requires_approval=False,
                amount=Decimal("0.00"),
                reason=exc.code,
            )
            self.db.add_audit(workflow_id, "refund_blocked", _json(blocked))
            return self._save(
                workflow_id,
                status="denied",
                detail=explain(blocked),
                intent=intent,
                decision=blocked,
            )
        return self._save(
            workflow_id,
            status="refunded",
            detail=f"Refund {refund_id} processed for {decision.amount:.2f} USD.",
            intent=intent,
            decision=decision,
            refund_id=refund_id,
            audit_event="refund_processed",
            audit_payload={"refund_id": refund_id, "amount": f"{decision.amount:.2f}"},
        )

    def _save(
        self,
        workflow_id: str,
        *,
        status: str,
        detail: str,
        intent: Intent | None = None,
        decision: EligibilityDecision | None = None,
        refund_id: str | None = None,
        audit_event: str | None = None,
        audit_payload: dict | None = None,
    ) -> WorkflowView:
        self.db.update_workflow(
            workflow_id,
            status=status,
            detail=detail,
            intent_json=intent.model_dump_json() if intent else None,
            decision_json=decision.model_dump_json() if decision else None,
            refund_id=refund_id,
            write_intent=intent is not None,
            write_decision=decision is not None,
            write_refund=refund_id is not None,
        )
        if audit_event:
            self.db.add_audit(workflow_id, audit_event, audit_payload or {})
        row = self.db.get_workflow(workflow_id)
        if row is None:
            raise WorkflowNotFound()
        return to_view(row)

    def _replay(self, row: dict) -> WorkflowView:
        self.db.add_audit(row["id"], "idempotent_replay", {})
        return to_view(row)

    def _require(self, workflow_id: str) -> dict:
        row = self.db.get_workflow(workflow_id)
        if row is None:
            raise WorkflowNotFound()
        return row


def to_view(row: dict) -> WorkflowView:
    intent = Intent.model_validate_json(row["intent_json"]) if row["intent_json"] else None
    decision = (
        EligibilityDecision.model_validate_json(row["decision_json"]) if row["decision_json"] else None
    )
    return WorkflowView(
        id=row["id"],
        customer_id=row["customer_id"],
        status=row["status"],
        message=row["message"],
        detail=row["detail"],
        intent=intent,
        decision=decision,
        refund_id=row["refund_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _json(model: Intent | EligibilityDecision) -> dict:
    return json.loads(model.model_dump_json())
