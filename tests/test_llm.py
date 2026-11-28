import json

import httpx
import pytest
from pydantic import ValidationError

from app.llm import IntentExtractionError, MockIntentExtractor, OpenAIIntentExtractor, parse_intent_payload


def test_mock_extractor_reads_order_amount_and_reason():
    intent = MockIntentExtractor().extract("Please refund ORD-1001 for $49.50, it arrived damaged")
    assert intent.intent == "refund"
    assert intent.order_id == "ORD-1001"
    assert str(intent.amount) == "49.50"
    assert intent.reason == "damaged"


def test_parse_intent_payload_accepts_decimal_strings():
    intent = parse_intent_payload(
        {"intent": "refund", "order_id": "ORD-1001", "reason": "damaged", "amount": "12.50"}
    )
    assert str(intent.amount) == "12.50"


def test_parse_intent_payload_rejects_unknown_intent():
    with pytest.raises(ValidationError):
        parse_intent_payload(
            {"intent": "cancel", "order_id": None, "reason": None, "amount": None}
        )


def test_openai_extractor_uses_structured_output(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "intent": "refund",
                                    "order_id": "ORD-1001",
                                    "reason": "damaged",
                                    "amount": "49.00",
                                }
                            )
                        }
                    }
                ]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers, json):
            captured["url"] = url
            captured["schema"] = json["response_format"]
            captured["auth"] = headers["Authorization"]
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    intent = OpenAIIntentExtractor("test-key", model="gpt-test").extract("refund ORD-1001")
    assert intent.order_id == "ORD-1001"
    assert captured["schema"]["type"] == "json_schema"
    assert captured["schema"]["json_schema"]["strict"] is True
    assert captured["auth"] == "Bearer test-key"


def test_openai_extractor_hides_transport_failures(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "Client", FakeClient)
    with pytest.raises(IntentExtractionError):
        OpenAIIntentExtractor("test-key").extract("refund please")
