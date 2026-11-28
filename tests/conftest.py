import pytest
from fastapi.testclient import TestClient

from app.llm import MockIntentExtractor
from app.main import create_app


@pytest.fixture
def client(tmp_path) -> TestClient:
    app = create_app(str(tmp_path / "refund.db"), extractor=MockIntentExtractor())
    return TestClient(app)


def post_refund(client: TestClient, message: str, *, customer: str = "cust-1", key: str = "idem-key-01"):
    return client.post(
        "/v1/refund-requests",
        json={"customer_id": customer, "message": message},
        headers={"Idempotency-Key": key},
    )
