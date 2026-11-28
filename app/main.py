"""HTTP API for the refund workflow."""

import json
import os
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.db import Database
from app.llm import IntentExtractor, build_extractor
from app.orchestrator import InvalidTransition, Orchestrator, WorkflowNotFound
from app.schemas import ApproveIn, AuditEntry, RefundRequestIn, RejectIn, WorkflowView
from app.tools.orders import OrderLookup
from app.tools.refunds import RefundTool


def create_app(db_path: str | None = None, extractor: IntentExtractor | None = None) -> FastAPI:
    path = db_path or os.environ.get("REFUND_DB_PATH", "data/refund.db")
    database = Database(path)
    orchestrator = Orchestrator(
        db=database,
        extractor=extractor or build_extractor(),
        orders=OrderLookup(),
        refunds=RefundTool(database),
    )
    app = FastAPI(title="Refund Workflow Agent", version="0.1.0")
    app.state.orchestrator = orchestrator
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    @app.exception_handler(WorkflowNotFound)
    def _missing(_: object, __: WorkflowNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Workflow not found."})

    @app.exception_handler(InvalidTransition)
    def _conflict(_: object, exc: InvalidTransition) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"detail": f"Action is not allowed while the workflow is {exc.status}."},
        )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/v1/refund-requests", response_model=WorkflowView)
    def create_request(
        body: RefundRequestIn,
        idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)],
    ) -> WorkflowView:
        return orchestrator.submit(body.customer_id, body.message, idempotency_key)

    @app.get("/v1/refund-requests/{workflow_id}", response_model=WorkflowView)
    def get_request(workflow_id: str) -> WorkflowView:
        return orchestrator.get(workflow_id)

    @app.post("/v1/refund-requests/{workflow_id}/approve", response_model=WorkflowView)
    def approve_request(workflow_id: str, body: ApproveIn | None = None) -> WorkflowView:
        approver = body.approver if body else "human"
        return orchestrator.approve(workflow_id, approver)

    @app.post("/v1/refund-requests/{workflow_id}/reject", response_model=WorkflowView)
    def reject_request(workflow_id: str, body: RejectIn | None = None) -> WorkflowView:
        review = body or RejectIn()
        return orchestrator.reject(workflow_id, review.approver, review.reason)

    @app.get("/v1/refund-requests/{workflow_id}/audit", response_model=list[AuditEntry])
    def get_audit(workflow_id: str) -> list[AuditEntry]:
        entries = []
        for row in orchestrator.audit(workflow_id):
            entries.append(
                AuditEntry(
                    id=row["id"],
                    workflow_id=row["workflow_id"],
                    event=row["event"],
                    payload=json.loads(row["payload_json"]),
                    created_at=row["created_at"],
                )
            )
        return entries

    return app


def __getattr__(name: str) -> FastAPI:
    """Build the default app on first use so imports and tests do not open a database."""
    if name == "app":
        value = create_app()
        globals()["app"] = value
        return value
    raise AttributeError(name)
