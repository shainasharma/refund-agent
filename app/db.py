"""SQLite persistence for workflows, refunds, and the audit log."""

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from app.errors import RefundError

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL,
    intent_json TEXT,
    decision_json TEXT,
    refund_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (customer_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL UNIQUE,
    order_id TEXT NOT NULL,
    amount TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (workflow_id) REFERENCES workflows(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    event TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (workflow_id) REFERENCES workflows(id)
);

CREATE INDEX IF NOT EXISTS idx_audit_workflow ON audit_log(workflow_id);
CREATE INDEX IF NOT EXISTS idx_refunds_order ON refunds(order_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._setup()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _setup(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def create_workflow(
        self,
        workflow_id: str,
        customer_id: str,
        idempotency_key: str,
        message: str,
        detail: str,
    ) -> bool:
        now = utc_now()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO workflows (
                    id, customer_id, idempotency_key, message, status, detail,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'received', ?, ?, ?)
                """,
                (workflow_id, customer_id, idempotency_key, message, detail, now, now),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            conn.rollback()
            return False
        finally:
            conn.close()

    def update_workflow(
        self,
        workflow_id: str,
        *,
        status: str,
        detail: str,
        intent_json: str | None = None,
        decision_json: str | None = None,
        refund_id: str | None = None,
        write_intent: bool = False,
        write_decision: bool = False,
        write_refund: bool = False,
    ) -> None:
        assignments = ["status = ?", "detail = ?", "updated_at = ?"]
        values: list[object] = [status, detail, utc_now()]
        if write_intent:
            assignments.append("intent_json = ?")
            values.append(intent_json)
        if write_decision:
            assignments.append("decision_json = ?")
            values.append(decision_json)
        if write_refund:
            assignments.append("refund_id = ?")
            values.append(refund_id)
        values.append(workflow_id)
        conn = self._connect()
        try:
            conn.execute(
                f"UPDATE workflows SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            conn.commit()
        finally:
            conn.close()

    def get_workflow(self, workflow_id: str) -> dict | None:
        return self._one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))

    def get_by_idempotency(self, customer_id: str, idempotency_key: str) -> dict | None:
        return self._one(
            "SELECT * FROM workflows WHERE customer_id = ? AND idempotency_key = ?",
            (customer_id, idempotency_key),
        )

    def add_audit(self, workflow_id: str, event: str, payload: dict) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO audit_log (workflow_id, event, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (workflow_id, event, json.dumps(payload, default=str), utc_now()),
            )
            conn.commit()
        finally:
            conn.close()

    def list_audit(self, workflow_id: str) -> list[dict]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE workflow_id = ? ORDER BY id ASC",
                (workflow_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def create_refund(self, workflow_id: str, order_id: str, amount: Decimal) -> str:
        """Insert one processed refund. Replays for the same workflow return the original id."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM refunds WHERE workflow_id = ?",
                (workflow_id,),
            ).fetchone()
            if existing:
                conn.commit()
                return str(existing["id"])
            other = conn.execute(
                "SELECT id FROM refunds WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            if other:
                conn.rollback()
                raise RefundError("order_already_refunded")
            refund_id = "rf_" + uuid.uuid4().hex[:12]
            conn.execute(
                """
                INSERT INTO refunds (id, workflow_id, order_id, amount, status, created_at)
                VALUES (?, ?, ?, ?, 'processed', ?)
                """,
                (refund_id, workflow_id, order_id, format(amount, "f"), utc_now()),
            )
            conn.commit()
            return refund_id
        except RefundError:
            raise
        except sqlite3.IntegrityError:
            conn.rollback()
            row = self.get_refund_for_workflow(workflow_id)
            if row:
                return str(row["id"])
            raise RefundError("order_already_refunded")
        finally:
            conn.close()

    def get_refund_for_workflow(self, workflow_id: str) -> dict | None:
        return self._one("SELECT * FROM refunds WHERE workflow_id = ?", (workflow_id,))

    def _one(self, sql: str, params: tuple) -> dict | None:
        conn = self._connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()
