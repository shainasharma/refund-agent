"""Offline checks for the mock intent extractor."""

import json
from decimal import Decimal
from pathlib import Path

from app.llm import MockIntentExtractor
from app.schemas import Intent

CASES_PATH = Path(__file__).with_name("cases.json")


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    payload = json.loads(path.read_text())
    return list(payload["cases"])


def compare_case(case: dict, intent: Intent) -> list[str]:
    errors: list[str] = []
    if intent.intent != case["intent"]:
        errors.append(f"intent {intent.intent!r} != {case['intent']!r}")
    if intent.order_id != case["order_id"]:
        errors.append(f"order_id {intent.order_id!r} != {case['order_id']!r}")
    if intent.reason != case["reason"]:
        errors.append(f"reason {intent.reason!r} != {case['reason']!r}")
    expected_amount = None if case["amount"] is None else Decimal(case["amount"])
    if intent.amount != expected_amount:
        errors.append(f"amount {intent.amount!r} != {expected_amount!r}")
    return errors


def run_cases(extractor: MockIntentExtractor | None = None) -> list[str]:
    extractor = extractor or MockIntentExtractor()
    failures: list[str] = []
    for index, case in enumerate(load_cases(), start=1):
        intent = extractor.extract(case["message"])
        errors = compare_case(case, intent)
        if errors:
            failures.append(f"case {index}: " + "; ".join(errors))
    return failures


def main() -> int:
    failures = run_cases()
    if failures:
        for failure in failures:
            print(failure)
        return 1
    print(f"{len(load_cases())} intent cases passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
