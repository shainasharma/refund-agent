
"""Intent extraction. Tests and the default runtime use the mock extractor."""

import json
import os
import re
from typing import Protocol

import httpx
from pydantic import ValidationError

from app.schemas import Intent
from dotenv import load_dotenv
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)
_REFUND_WORDS = ("refund", "money back", "return")
_ORDER = re.compile(r"\b(ORD-\d+)\b", re.IGNORECASE)
_AMOUNT = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")

_INTENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "intent": {"type": "string", "enum": ["refund", "other"]},
        "order_id": {"type": ["string", "null"]},
        "reason": {"type": ["string", "null"]},
        "amount": {"type": ["string", "null"]},
    },
    "required": ["intent", "order_id", "reason", "amount"],
}

_SYSTEM_PROMPT = (
    "Extract the customer's intent. "
    "Use intent=refund only when they ask for a refund, return, or money back. "
    "order_id must look like ORD-1001 or be null. "
    "amount is a decimal string such as 49.00, or null when they do not name an amount. "
    "reason is a short snake_case label, or null. "
    "Return only data matching the supplied JSON schema."
)


class IntentExtractionError(Exception):
    """The model response could not be turned into a valid intent."""


class IntentExtractor(Protocol):
    def extract(self, message: str) -> Intent:
        """Return a structured intent for a customer message."""


class MockIntentExtractor:
    """Keyword extractor with the same Intent shape as the live model."""

    def extract(self, message: str) -> Intent:
        lowered = message.lower()
        is_refund = any(word in lowered for word in _REFUND_WORDS)
        order_match = _ORDER.search(message)
        amount_match = _AMOUNT.search(message)

        return Intent(
            intent="refund" if is_refund else "other",
            order_id=order_match.group(1).upper() if order_match else None,
            reason=_reason(lowered) if is_refund else None,
            amount=amount_match.group(1) if amount_match else None,
        )


class HuggingFaceIntentExtractor:
    """Intent extractor using GPT-OSS through Hugging Face Inference Providers."""

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b:fireworks-ai",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.url = "https://router.huggingface.co/v1/chat/completions"

    def extract(self, message: str) -> Intent:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": message},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "customer_intent",
                    "strict": True,
                    "schema": _INTENT_SCHEMA,
                },
            },
        }

        try:
            with httpx.Client(timeout=60.0) as client:
                response = client.post(
                    self.url,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                response.raise_for_status()

            result = response.json()
            content = result["choices"][0]["message"]["content"]

            if not content:
                raise IntentExtractionError("The model returned an empty response.")

            return parse_intent_payload(json.loads(content))

        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
            ValidationError,
        ) as exc:
            raise IntentExtractionError(
                "Hugging Face intent extraction failed."
            ) from exc


def parse_intent_payload(data: dict) -> Intent:
    return Intent.model_validate(data)


def build_extractor() -> IntentExtractor:
    mode = os.environ.get("LLM_MODE", "mock").lower()
    if mode == "groq":
        api_key = os.environ.get("GROQ_API_KEY")

        if not api_key:
            raise RuntimeError("GROQ_API_KEY is required")

        model = os.environ.get(
            "GROQ_MODEL",
            "openai/gpt-oss-120b",
        )

        return GroqIntentExtractor(api_key=api_key, model=model)

    if mode == "huggingface":
        api_key = os.environ.get("HF_TOKEN")

        if not api_key:
            raise RuntimeError(
                "HF_TOKEN is required when LLM_MODE=huggingface"
            )

        model = os.environ.get(
            "HF_MODEL",
            "openai/gpt-oss-120b:fireworks-ai",
        )

        return HuggingFaceIntentExtractor(
            api_key=api_key,
            model=model,
        )

    if mode == "mock":
        return MockIntentExtractor()

    raise ValueError(f"Unsupported LLM_MODE: {mode}")

class GroqIntentExtractor:
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def extract(self, message: str) -> Intent:
        schema = json.dumps(Intent.model_json_schema())

        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Extract the customer's intent from their message. "
                            "Return JSON matching this schema: "
                            f"{schema}. "
                            "Use intent='refund' for refund requests. "
                            "Use intent='other' otherwise. "
                            "Never invent an order_id or amount. "
                            "Use null when information is missing."
                        ),
                    },
                    {
                        "role": "user",
                        "content": message,
                    },
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0,
            },
            timeout=30,
        )

        response.raise_for_status()

        data = response.json()
        content = data["choices"][0]["message"]["content"]

        return Intent.model_validate_json(content)
    
def _reason(lowered: str) -> str:
    if "damag" in lowered:
        return "damaged"
    if "wrong" in lowered:
        return "wrong_item"
    if (
        "late" in lowered
        or "never arrived" in lowered
        or "not received" in lowered
    ):
        return "not_received"
    return "customer_request"
