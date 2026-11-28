# Refund workflow agent

Small FastAPI service that turns a customer message into a refund decision. A language model extracts intent. Deterministic rules decide eligibility, ownership, and whether a person must approve the refund. SQLite stores the workflow, the refund, and an append-only audit log.

The default extractor is an offline keyword parser with the same Pydantic output as the live model, so the prototype runs without an API key.

## Layout

```
app/main.py            HTTP API
app/llm.py             Intent extraction and structured output
app/orchestrator.py    Workflow steps and state transitions
app/rules.py           Eligibility rules
app/tools/orders.py    Mock order lookup
app/tools/refunds.py   Refund processing
app/db.py              SQLite workflows, refunds, and audit log
evaluation/            Fixed intent cases
tests/                 Rules, workflow, API, and extractor tests
```

## Rules

A refund is issued only when every check below passes.

- The message is a refund request and includes an order id.
- The order exists and `customer_id` on the request matches the order. In this prototype the request `customer_id` is the caller identity.
- The order is `delivered` and the delivery date is within 30 days.
- The amount is the requested amount, or the order total when the customer does not name one. It must be greater than zero and no higher than the order total.
- The order has not already been refunded.
- Amounts above $100.00 stay in `pending_approval` until `POST /approve`. $100.00 and below are processed immediately.
- The same customer and `Idempotency-Key` always returns the original workflow. The refund tool also refuses a second refund for the same workflow or the same order.

## Run

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The refund desk UI is served at `http://127.0.0.1:8000/`. Its TypeScript source is in `ui/src/main.ts`; after changing it, install the UI dependencies and rebuild the served bundle:

```bash
npm install
npm run build
```

```bash
curl -s -X POST http://127.0.0.1:8000/v1/refund-requests \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-key-001' \
  -d '{"customer_id":"cust-1","message":"Please refund ORD-1001, it arrived damaged"}'
```

Approve a refund that is waiting for review:

```bash
curl -s -X POST http://127.0.0.1:8000/v1/refund-requests/WORKFLOW_ID/approve \
  -H 'Content-Type: application/json' \
  -d '{"approver":"reviewer-1"}'
```

Set `LLM_MODE=openai` and `OPENAI_API_KEY` to call the live model. `OPENAI_MODEL` defaults to `gpt-4o-mini`. The model must return the intent JSON schema; eligibility still comes from `app/rules.py`.

Mock orders live in `app/tools/orders.py`. `cust-1` owns `ORD-1001` ($49, auto) and `ORD-1002` ($180, approval). `ORD-1003` belongs to `cust-2`.

## Tests

```bash
pytest
python -m evaluation.run_eval
```

Business denials return HTTP 200 with `status` of `denied` or `needs_info`. Missing workflows return 404. Approving or rejecting a workflow that is not waiting for review returns 409. Invalid bodies and idempotency keys return 422. A failed intent call is stored as `error` and does not create a refund.
