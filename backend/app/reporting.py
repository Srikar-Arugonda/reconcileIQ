"""Read-only financial summaries and activity for the dashboard."""

import json
from collections import Counter

from sqlalchemy import Engine

from .reconciliation.service import read_snapshot
from .review import current_revision

CLASSIFICATIONS = (
    "RECONCILED", "STRONG_MATCH", "NEEDS_REVIEW", "AMBIGUOUS", "REJECTED", "UNMATCHED",
)


def dashboard(engine: Engine) -> dict:
    snapshot = read_snapshot(engine)
    results = snapshot.reconcile()["results"]
    counts = Counter(row["classification"] for row in results)
    settled = {settlement.invoice_id for settlement in snapshot.settlements}
    # Python integers preserve exact totals even beyond SQLite's signed SUM range.
    invoiced = sum(item.amount_paise for item in snapshot.invoices)
    received = sum(item.amount_paise for item in snapshot.payments)
    reconciled = sum(item.amount_paise for item in snapshot.invoices if item.invoice_id in settled)
    overdue = sum(
        item.invoice_id not in settled and item.due_date < snapshot.as_of
        for item in snapshot.invoices
    )
    return {
        "revision": snapshot.revision,
        "as_of": snapshot.as_of.isoformat(),
        "currency": "INR",
        "total_invoiced_paise": str(invoiced),
        "total_received_paise": str(received),
        "total_reconciled_paise": str(reconciled),
        "outstanding_paise": str(invoiced - reconciled),
        "unreconciled_received_paise": str(received - reconciled),
        "transactions_requiring_review": len(snapshot.payments) - counts["RECONCILED"],
        "overdue_invoices": overdue,
        "classification_counts": {key: counts[key] for key in CLASSIFICATIONS},
    }


def audit_events(engine: Engine) -> dict:
    with engine.connect() as db:
        db.exec_driver_sql("BEGIN")
        revision = current_revision(db)
        rows = db.exec_driver_sql("""
            SELECT e.event_id, e.occurred_at, e.actor, e.kind, e.previous_state, e.new_state,
                   e.mode, e.note, e.evidence, e.import_id, e.settlement_id,
                   coalesce(e.transaction_id, s.transaction_id) AS transaction_id,
                   coalesce(e.invoice_id, s.invoice_id) AS invoice_id, s.amount_paise,
                   i.dataset, i.filename, i.outcome, i.total_rows, i.valid_rows,
                   i.imported_rows, i.duplicate_rows, i.invalid_rows, i.conflict_rows
            FROM audit_events e
            LEFT JOIN imports i ON i.import_id = e.import_id
            LEFT JOIN settlements s ON s.settlement_id = e.settlement_id
            ORDER BY e.occurred_at DESC, e.event_id DESC
        """)
        items = []
        for row in rows.mappings():
            event = dict(row)
            counts = {
                key: event.pop(f"{key}_rows")
                for key in ("total", "valid", "imported", "duplicate", "invalid", "conflict")
            }
            batch = {key: event.pop(key) for key in ("dataset", "filename", "outcome")}
            event["import"] = {**batch, "counts": counts} if row["import_id"] is not None else None
            for key in ("event_id", "import_id", "settlement_id", "amount_paise"):
                if event[key] is not None:
                    event[key] = str(event[key])
            if event["evidence"]:
                event["evidence"] = json.loads(event["evidence"])
            items.append(event)
        return {"revision": revision, "items": items}
