"""Review snapshots and atomic decisions for the local reconciliation workflow."""

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .reconciliation.service import run_reconciliation


class ReviewError(Exception):
    def __init__(self, status: int, code: str, message: str, revision: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.revision = revision


def current_revision(db: Connection) -> str:
    return str(db.exec_driver_sql("SELECT coalesce(max(event_id), 0) FROM audit_events").scalar_one())


def settlement_item(row) -> dict:
    return dict(row._mapping, settlement_id=str(row.settlement_id), amount_paise=str(row.amount_paise))


def records(engine: Engine, dataset: str) -> dict:
    with engine.connect() as db:
        db.exec_driver_sql("BEGIN")
        result = {"revision": current_revision(db), "items": []}
        if dataset == "settlements":
            rows = db.exec_driver_sql("SELECT * FROM settlements ORDER BY settlement_id")
            result["items"] = [settlement_item(row) for row in rows]
            return result

        if dataset == "invoices":
            result["as_of"] = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
            rows = db.exec_driver_sql("""
                SELECT i.*, s.settlement_id AS active_settlement_id FROM invoices i
                LEFT JOIN settlements s ON s.invoice_id = i.invoice_id AND s.reversed_at IS NULL
                ORDER BY i.invoice_id
            """)
        else:
            rows = db.exec_driver_sql("""
                SELECT p.*, s.settlement_id AS active_settlement_id FROM payments p
                LEFT JOIN settlements s ON s.transaction_id = p.transaction_id AND s.reversed_at IS NULL
                ORDER BY p.transaction_id
            """)
        for row in rows.mappings():
            item = dict(row, amount_paise=str(row["amount_paise"]), import_id=str(row["import_id"]))
            if item["active_settlement_id"] is not None:
                item["active_settlement_id"] = str(item["active_settlement_id"])
            if dataset == "invoices":
                item["overdue"] = item["active_settlement_id"] is None and item["due_date"] < result["as_of"]
            result["items"].append(item)
        return result


def audit(db: Connection, kind: str, timestamp: str, previous: str, state: str,
          *, settlement_id=None, pair=(None, None), mode=None, note=None, evidence=None) -> str:
    try:
        event_id = db.exec_driver_sql("""
            INSERT INTO audit_events (
                occurred_at, actor, kind, previous_state, new_state, settlement_id,
                transaction_id, invoice_id, mode, note, evidence
            ) VALUES (?, 'local_user', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING event_id
        """, (timestamp, kind, previous, state, settlement_id, *pair, mode, note,
              json.dumps(evidence) if evidence else None)).scalar_one()
    except SQLAlchemyError as error:
        raise ReviewError(500, "AUDIT_FAILED", "Could not record decision. Changes rolled back.") from error
    return str(event_id)


def decide(engine: Engine, transaction_id: str, invoice_id: str, revision: str,
           *, mode: str | None = None, note: str | None = None) -> tuple[int, dict]:
    """An approval supplies its mode. A rejection always requires a live suggestion."""
    pair = (transaction_id, invoice_id)
    # Score outside the writer lock. Both revisions must still match before mutation.
    snapshot = run_reconciliation(engine)
    candidate = next(
        (item for item in snapshot["suggestions"]
         if (item["transaction_id"], item["invoice_id"]) == pair), None
    )
    with engine.begin() as db:
        db.exec_driver_sql("BEGIN IMMEDIATE")
        current = current_revision(db)
        active = db.exec_driver_sql("""
            SELECT * FROM settlements WHERE reversed_at IS NULL
            AND (transaction_id = ? OR invoice_id = ?)
        """, pair).first()
        rejected = db.exec_driver_sql(
            "SELECT 1 FROM rejections WHERE transaction_id = ? AND invoice_id = ?", pair
        ).first() is not None
        rejection = dict(transaction_id=transaction_id, invoice_id=invoice_id, state="rejected")
        if mode and active and (active.transaction_id, active.invoice_id) == pair:
            return 200, dict(revision=current, settlement=settlement_item(active))
        if not mode and rejected:
            return 200, dict(revision=current, **rejection)
        if revision != current or snapshot["revision"] != current:
            raise ReviewError(409, "STALE_REVIEW", "Refresh records and review again.", current)

        amounts = db.exec_driver_sql("""
            SELECT p.amount_paise AS paid, i.amount_paise AS invoiced
            FROM payments p CROSS JOIN invoices i
            WHERE p.transaction_id = ? AND i.invoice_id = ?
        """, pair).first()
        if amounts is None:
            raise ReviewError(404, "RECORD_NOT_FOUND", "Unknown payment or invoice.", current)
        if active:
            raise ReviewError(409, "ALREADY_SETTLED", "Payment or invoice already settled.", current)
        if mode != "manual" and candidate is None:
            raise ReviewError(409, "NOT_SUGGESTED", "Select a current suggestion.", current)
        if amounts.paid != amounts.invoiced:
            raise ReviewError(422, "AMOUNT_MISMATCH", "Amounts must match exactly.", current)

        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        if not mode:
            db.exec_driver_sql("INSERT INTO rejections (transaction_id, invoice_id) VALUES (?, ?)", pair)
            event = audit(db, "reject", now, "eligible", "rejected", pair=pair, note=note)
            return 201, dict(revision=event, **rejection)

        if rejected:
            db.exec_driver_sql("DELETE FROM rejections WHERE transaction_id = ? AND invoice_id = ?", pair)
        try:
            settlement = db.exec_driver_sql("""
                INSERT INTO settlements (transaction_id, invoice_id, amount_paise, approved_at)
                VALUES (?, ?, ?, ?) RETURNING *
            """, (*pair, amounts.invoiced, now)).one()
        except IntegrityError as error:
            if getattr(error.orig, "sqlite_errorname", "") != "SQLITE_CONSTRAINT_UNIQUE":
                raise ReviewError(500, "WRITE_FAILED", "Could not save settlement.", current) from error
            raise ReviewError(409, "ALREADY_SETTLED", "Refresh the payment and invoice.", current) from error
        event = audit(db, "approve", now, "rejected" if rejected else "eligible", "active",
                      settlement_id=settlement.settlement_id, mode=mode, evidence=candidate)
        return 201, dict(revision=event, settlement=settlement_item(settlement))


def reverse(engine: Engine, settlement_id: int, note: str | None) -> dict:
    with engine.begin() as db:
        db.exec_driver_sql("BEGIN IMMEDIATE")
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        row = db.exec_driver_sql("""
            UPDATE settlements SET reversed_at = ?
            WHERE settlement_id = ? AND reversed_at IS NULL RETURNING *
        """, (now, settlement_id)).first()
        if row is None:
            row = db.exec_driver_sql(
                "SELECT * FROM settlements WHERE settlement_id = ?", (settlement_id,)
            ).first()
            revision = current_revision(db)
            if row is None:
                raise ReviewError(404, "RECORD_NOT_FOUND", "Unknown settlement.", revision)
        else:
            revision = audit(db, "reverse", now, "active", "reversed",
                             settlement_id=settlement_id, note=note)
        return dict(revision=revision, settlement=settlement_item(row))
