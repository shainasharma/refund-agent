from app.llm import IntentExtractionError, MockIntentExtractor
from app.orchestrator import InvalidTransition, Orchestrator, WorkflowNotFound
from app.tools.orders import OrderLookup
from app.tools.refunds import RefundTool
import pytest

from app.db import Database


class BoomExtractor:
    def extract(self, message: str):
        raise IntentExtractionError("model unavailable")


def make_orchestrator(tmp_path, extractor=None) -> Orchestrator:
    db = Database(str(tmp_path / "refund.db"))
    return Orchestrator(
        db=db,
        extractor=extractor or MockIntentExtractor(),
        orders=OrderLookup(),
        refunds=RefundTool(db),
    )


def test_small_refund_is_processed_once(tmp_path):
    orch = make_orchestrator(tmp_path)
    first = orch.submit("cust-1", "Please refund ORD-1001", "idem-0001")
    second = orch.submit("cust-1", "Please refund ORD-1001", "idem-0001")
    assert first.status == "refunded"
    assert first.refund_id is not None
    assert second.id == first.id
    assert second.refund_id == first.refund_id
    events = [row["event"] for row in orch.audit(first.id)]
    assert events.count("refund_processed") == 1
    assert "idempotent_replay" in events


def test_large_refund_waits_for_approval_and_reject_blocks_payment(tmp_path):
    orch = make_orchestrator(tmp_path)
    pending = orch.submit("cust-1", "Please refund ORD-1002", "idem-0002")
    assert pending.status == "pending_approval"
    assert pending.refund_id is None
    rejected = orch.reject(pending.id, "reviewer-1", "needs a photo")
    assert rejected.status == "rejected"
    assert orch.db.get_refund_for_workflow(pending.id) is None
    with pytest.raises(InvalidTransition):
        orch.approve(pending.id, "reviewer-1")


def test_approval_issues_one_refund_and_second_request_is_blocked(tmp_path):
    orch = make_orchestrator(tmp_path)
    first = orch.submit("cust-1", "Refund ORD-1002 please", "idem-0003")
    second = orch.submit("cust-1", "Refund ORD-1002 please", "idem-0004")
    approved = orch.approve(first.id, "reviewer-1")
    assert approved.status == "refunded"
    blocked = orch.approve(second.id, "reviewer-2")
    assert blocked.status == "denied"
    assert blocked.decision is not None
    assert blocked.decision.reason == "order_already_refunded"
    with pytest.raises(InvalidTransition):
        orch.approve(first.id, "reviewer-1")


def test_ownership_window_and_missing_intent_do_not_refund(tmp_path):
    orch = make_orchestrator(tmp_path)
    mismatch = orch.submit("cust-1", "Please refund ORD-1003", "idem-0005")
    window = orch.submit("cust-1", "Please refund ORD-1004", "idem-0006")
    missing = orch.submit("cust-1", "Please refund my last purchase", "idem-0007")
    other = orch.submit("cust-1", "Where is my package?", "idem-0008")
    assert mismatch.decision.reason == "customer_mismatch"
    assert window.decision.reason == "outside_return_window"
    assert missing.status == "needs_info"
    assert other.status == "needs_info"
    assert all(item.refund_id is None for item in (mismatch, window, missing, other))


def test_extractor_failure_does_not_refund(tmp_path):
    orch = make_orchestrator(tmp_path, BoomExtractor())
    result = orch.submit("cust-1", "Please refund ORD-1001", "idem-0009")
    assert result.status == "error"
    assert result.refund_id is None
    assert orch.audit(result.id)[-1]["event"] == "intent_failed"


def test_unknown_workflow(tmp_path):
    orch = make_orchestrator(tmp_path)
    with pytest.raises(WorkflowNotFound):
        orch.get("wf_missing")
