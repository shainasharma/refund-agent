from tests.conftest import post_refund


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_auto_refund_and_idempotent_replay(client):
    first = post_refund(client, "Please refund ORD-1001", key="idem-api-01")
    second = post_refund(client, "Please refund ORD-1001", key="idem-api-01")
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "refunded"
    assert body["decision"]["requires_approval"] is False
    assert body["decision"]["amount"] == "49.00"
    assert second.json()["id"] == body["id"]
    assert second.json()["refund_id"] == body["refund_id"]

    audit = client.get(f"/v1/refund-requests/{body['id']}/audit")
    events = [item["event"] for item in audit.json()]
    assert events.count("refund_processed") == 1
    assert "idempotent_replay" in events


def test_approval_and_conflict(client):
    created = post_refund(client, "Please refund ORD-1002", key="idem-api-02")
    workflow_id = created.json()["id"]
    assert created.json()["status"] == "pending_approval"

    approved = client.post(
        f"/v1/refund-requests/{workflow_id}/approve",
        json={"approver": "reviewer-1"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "refunded"

    again = client.post(
        f"/v1/refund-requests/{workflow_id}/approve",
        json={"approver": "reviewer-1"},
    )
    assert again.status_code == 409


def test_reject_pending_refund(client):
    created = post_refund(client, "Please refund ORD-1002", key="idem-api-03")
    workflow_id = created.json()["id"]
    rejected = client.post(
        f"/v1/refund-requests/{workflow_id}/reject",
        json={"approver": "reviewer-1", "reason": "missing photo"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["refund_id"] is None


def test_validation_and_missing_workflow(client):
    missing_header = client.post(
        "/v1/refund-requests",
        json={"customer_id": "cust-1", "message": "Please refund ORD-1001"},
    )
    short_key = post_refund(client, "Please refund ORD-1001", key="short")
    bad_customer = post_refund(client, "Please refund ORD-1001", customer="cust 1", key="idem-api-04")
    missing = client.get("/v1/refund-requests/wf_missing")
    assert missing_header.status_code == 422
    assert short_key.status_code == 422
    assert bad_customer.status_code == 422
    assert missing.status_code == 404


def test_same_idempotency_key_is_scoped_to_the_customer(client):
    owner = post_refund(client, "Please refund ORD-1003", customer="cust-2", key="shared-key-1")
    other = post_refund(client, "Please refund ORD-1003", customer="cust-1", key="shared-key-1")
    assert owner.json()["status"] == "refunded"
    assert other.json()["status"] == "denied"
    assert other.json()["decision"]["reason"] == "customer_mismatch"
    assert owner.json()["id"] != other.json()["id"]
