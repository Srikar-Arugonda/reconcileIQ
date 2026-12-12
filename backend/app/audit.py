"""Append events on the caller's transaction and read committed history."""

import json
from datetime import UTC, datetime

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError


class AuditWriteError(SQLAlchemyError):
    """An event could not be persisted. The caller must roll back its transaction."""


def utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def current_revision(db: Connection) -> str:
    return str(db.exec_driver_sql("SELECT coalesce(max(event_id), 0) FROM audit_events").scalar_one())


def append_event(
    db: Connection,
    kind: str,
    timestamp: str,
    previous: str | None,
    state: str,
    *,
    import_id: int | None = None,
    settlement_id: int | None = None,
    pair: tuple[str, str] | None = None,
    mode: str | None = None,
    note: str | None = None,
    evidence: dict | None = None,
) -> str:
    transaction_id, invoice_id = pair or (None, None)
    try:
        event_id = db.exec_driver_sql("""
            INSERT INTO audit_events (
                occurred_at, actor, kind, previous_state, new_state, import_id,
                settlement_id, transaction_id, invoice_id, mode, note, evidence
            ) VALUES (?, 'local_user', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING event_id
        """, (
            timestamp, kind, previous, state, import_id, settlement_id,
            transaction_id, invoice_id, mode, note,
            json.dumps(evidence) if evidence is not None else None,
        )).scalar_one()
    except SQLAlchemyError as error:
        raise AuditWriteError("Could not record audit event.") from error
    return str(event_id)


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
    # Older UTC timestamps omit fractional seconds at whole-second boundaries.
    items.sort(
        key=lambda item: (datetime.fromisoformat(item["occurred_at"]), int(item["event_id"])),
        reverse=True,
    )
    return {"revision": revision, "items": items}
