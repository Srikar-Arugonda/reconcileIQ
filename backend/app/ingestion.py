"""Atomic CSV imports. Only validated dataset names enter SQL identifiers."""

from datetime import UTC, datetime
from itertools import batched

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from .csv_validation import Batch, Dataset, parse_csv


class ImportFailure(Exception):
    def __init__(self, code: str, message: str, summary: dict | None = None):
        super().__init__(message)
        self.code = code
        self.summary = summary or {}


def classify(db: Connection, batch: Batch) -> tuple[list[dict], dict]:
    new = []
    duplicate = conflict = 0
    for keys in batched(batch.groups, 500):
        placeholders = ",".join("?" for _ in keys)
        rows = db.exec_driver_sql(
            f"SELECT * FROM {batch.dataset} WHERE {batch.key} IN ({placeholders})", keys
        ).mappings()
        stored = {row[batch.key]: dict(row) for row in rows}
        for identifier in keys:
            group = batch.groups[identifier]
            reference = stored.get(identifier, group[0][1])
            reference.pop("import_id", None)
            if any(record != reference for _, record in group):
                conflict += len(group)
                for line, _ in group:
                    batch.error("ID_CONFLICT", "Different records share this ID.",
                                line, batch.key, identifier)
            elif identifier in stored:
                duplicate += len(group)
            else:
                new.append(reference)
                duplicate += len(group) - 1

    if batch.total is None:
        return [], dict(total=None, valid=None, duplicate=None, invalid=None, conflict=None)
    counts = dict(total=batch.total, valid=len(new), duplicate=duplicate,
                  invalid=batch.total - len(new) - duplicate, conflict=conflict)
    return new, counts


def write_attempt(db: Connection, dataset: Dataset, filename: str,
                  outcome: str, counts: dict, records: list[dict]) -> dict:
    counts = {**counts, "imported": len(records)}
    result = db.exec_driver_sql("""
        INSERT INTO imports (filename, dataset, outcome, total_rows, valid_rows,
                             duplicate_rows, invalid_rows, conflict_rows, imported_rows)
        VALUES (:filename, :dataset, :outcome, :total, :valid, :duplicate,
                :invalid, :conflict, :imported)
    """, dict(filename=filename, dataset=dataset, outcome=outcome, **counts))
    import_id = result.lastrowid

    if records:
        # Column names come exclusively from the normalized record schema.
        columns = [*records[0], "import_id"]
        bindings = ", ".join(f":{name}" for name in columns)
        db.exec_driver_sql(
            f"INSERT INTO {dataset} ({', '.join(columns)}) VALUES ({bindings})",
            [dict(row, import_id=import_id) for row in records],
        )

    event = db.exec_driver_sql("""
        INSERT INTO audit_events (occurred_at, actor, kind, import_id, new_state)
        VALUES (?, 'local_user', 'import', ?, ?)
    """, (datetime.now(UTC).isoformat().replace("+00:00", "Z"), import_id, outcome))
    return dict(revision=str(event.lastrowid), import_id=str(import_id),
                dataset=dataset, filename=filename, outcome=outcome, counts=counts)


def import_csv(engine: Engine, dataset: Dataset, filename: str, content: bytes) -> dict:
    batch = parse_csv(dataset, content)
    counts = dict(total=None, valid=None, duplicate=None, invalid=None, conflict=None)
    committing = False
    try:
        with engine.begin() as db:
            db.exec_driver_sql("BEGIN IMMEDIATE")
            records, counts = classify(db, batch)
            outcome = "rejected" if batch.errors else "accepted"
            summary = write_attempt(db, dataset, filename, outcome, counts,
                                    [] if batch.errors else records)
            committing = True
    except SQLAlchemyError as error:
        if committing:
            raise ImportFailure("OUTCOME_UNKNOWN", "Check import history before retrying.") from error
        if isinstance(error, OperationalError) and "locked" in str(error.orig):
            raise ImportFailure("DATABASE_BUSY", "Database busy. Retry the upload.") from error
        # The financial transaction has rolled back. Record failure independently.
        try:
            with engine.begin() as db:
                failed = write_attempt(db, dataset, filename, "failed", counts, [])
        except SQLAlchemyError as failure:
            raise ImportFailure("AUDIT_FAILED", "Could not record the failed import.") from failure
        raise ImportFailure("WRITE_FAILED", "Import rolled back.", failed) from error

    if batch.errors:
        summary["error"] = {
            "code": "IMPORT_INVALID",
            "message": "Correct the CSV and resubmit the entire file.",
            "details": sorted(batch.errors, key=lambda item: item["row"] or 0),
        }
    return summary
