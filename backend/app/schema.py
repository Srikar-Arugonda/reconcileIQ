"""SQLite tables for ingestion and reconciliation."""

from sqlalchemy import Connection, Engine

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS imports (
        import_id INTEGER PRIMARY KEY,
        filename TEXT NOT NULL,
        dataset TEXT NOT NULL CHECK (dataset IN ('invoices', 'payments')),
        outcome TEXT NOT NULL CHECK (outcome IN ('accepted', 'rejected', 'failed')),
        total_rows INTEGER CHECK (total_rows >= 0),
        valid_rows INTEGER CHECK (valid_rows >= 0),
        duplicate_rows INTEGER CHECK (duplicate_rows >= 0),
        invalid_rows INTEGER CHECK (invalid_rows >= 0),
        conflict_rows INTEGER CHECK (conflict_rows BETWEEN 0 AND invalid_rows),
        imported_rows INTEGER NOT NULL CHECK (imported_rows >= 0),
        CHECK (total_rows = valid_rows + duplicate_rows + invalid_rows),
        CHECK (
            (outcome = 'accepted' AND total_rows IS NOT NULL AND
             valid_rows IS NOT NULL AND duplicate_rows IS NOT NULL AND
             invalid_rows IS 0 AND conflict_rows IS 0 AND imported_rows = valid_rows)
            OR (outcome != 'accepted' AND imported_rows = 0)
        )
    ) STRICT
    """,
    """
    CREATE TABLE IF NOT EXISTS invoices (
        invoice_id TEXT PRIMARY KEY CHECK (trim(invoice_id) <> ''),
        customer_name TEXT NOT NULL CHECK (trim(customer_name) <> ''),
        invoice_date TEXT NOT NULL,
        due_date TEXT NOT NULL CHECK (due_date >= invoice_date),
        amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
        import_id INTEGER NOT NULL REFERENCES imports(import_id),
        UNIQUE (invoice_id, amount_paise)
    ) STRICT
    """,
    """
    CREATE TABLE IF NOT EXISTS payments (
        transaction_id TEXT PRIMARY KEY CHECK (trim(transaction_id) <> ''),
        transaction_date TEXT NOT NULL,
        payer_name TEXT,
        description TEXT,
        amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
        import_id INTEGER NOT NULL REFERENCES imports(import_id),
        UNIQUE (transaction_id, amount_paise)
    ) STRICT
    """,
    """
    CREATE TABLE IF NOT EXISTS settlements (
        settlement_id INTEGER PRIMARY KEY,
        transaction_id TEXT NOT NULL,
        invoice_id TEXT NOT NULL,
        amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
        approved_at TEXT NOT NULL,
        reversed_at TEXT,
        FOREIGN KEY (transaction_id, amount_paise) REFERENCES payments(transaction_id, amount_paise),
        FOREIGN KEY (invoice_id, amount_paise) REFERENCES invoices(invoice_id, amount_paise)
    ) STRICT
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS active_invoice
    ON settlements(invoice_id) WHERE reversed_at IS NULL
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS active_payment
    ON settlements(transaction_id) WHERE reversed_at IS NULL
    """,
    """
    CREATE TRIGGER IF NOT EXISTS prevent_settlement_delete
    BEFORE DELETE ON settlements
    BEGIN
        SELECT RAISE(ABORT, 'Preserve settlement history');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS settlement_reversal_only
    BEFORE UPDATE ON settlements
    WHEN OLD.reversed_at IS NOT NULL OR NEW.reversed_at IS NULL
        OR OLD.settlement_id != NEW.settlement_id OR OLD.transaction_id != NEW.transaction_id
        OR OLD.invoice_id != NEW.invoice_id OR OLD.amount_paise != NEW.amount_paise
        OR OLD.approved_at != NEW.approved_at
    BEGIN
        SELECT RAISE(ABORT, 'Only reversal is allowed');
    END
    """,
    """
    CREATE TABLE IF NOT EXISTS rejections (
        transaction_id TEXT NOT NULL REFERENCES payments(transaction_id),
        invoice_id TEXT NOT NULL REFERENCES invoices(invoice_id),
        PRIMARY KEY (transaction_id, invoice_id)
    ) STRICT
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_events (
        event_id INTEGER PRIMARY KEY,
        occurred_at TEXT NOT NULL,
        actor TEXT NOT NULL,
        kind TEXT NOT NULL,
        import_id INTEGER UNIQUE REFERENCES imports(import_id),
        previous_state TEXT,
        new_state TEXT NOT NULL,
        CHECK (kind != 'import' OR import_id IS NOT NULL)
    ) STRICT
    """,
)


def add_review_columns(db: Connection) -> None:
    """Extend existing import histories without replacing their event IDs."""
    existing = {row.name for row in db.exec_driver_sql("PRAGMA table_info(audit_events)")}
    columns = {
        "invoice_id": "TEXT REFERENCES invoices(invoice_id)",
        "transaction_id": "TEXT REFERENCES payments(transaction_id)",
        "settlement_id": "INTEGER REFERENCES settlements(settlement_id)",
        "mode": "TEXT CHECK (mode IN ('suggested', 'manual'))",
        "note": "TEXT",
        "evidence": "TEXT CHECK (evidence IS NULL OR json_valid(evidence))",
    }
    for name, definition in columns.items():
        if name not in existing:
            db.exec_driver_sql(f"ALTER TABLE audit_events ADD COLUMN {name} {definition}")
    db.exec_driver_sql("""
        CREATE UNIQUE INDEX IF NOT EXISTS settlement_event_kind
        ON audit_events(settlement_id, kind) WHERE settlement_id IS NOT NULL
    """)
    db.exec_driver_sql("""
        CREATE TRIGGER IF NOT EXISTS validate_review_event
        BEFORE INSERT ON audit_events
        WHEN NEW.kind != 'import'
        BEGIN
            SELECT RAISE(ABORT, 'Invalid decision event')
            WHERE NEW.import_id IS NOT NULL OR NOT (
                (NEW.kind = 'reject' AND NEW.invoice_id IS NOT NULL
                 AND NEW.transaction_id IS NOT NULL AND NEW.settlement_id IS NULL
                 AND NEW.previous_state IS 'eligible' AND NEW.new_state = 'rejected')
                OR
                (NEW.kind IN ('approve', 'reverse') AND NEW.settlement_id IS NOT NULL
                 AND NEW.invoice_id IS NULL AND NEW.transaction_id IS NULL
                 AND ((NEW.kind = 'approve' AND NEW.mode IS NOT NULL
                       AND (NEW.previous_state IS 'eligible' OR NEW.previous_state IS 'rejected')
                       AND NEW.new_state = 'active')
                      OR (NEW.kind = 'reverse' AND NEW.previous_state IS 'active'
                          AND NEW.new_state = 'reversed')))
            );
        END
    """)


def initialize_schema(engine: Engine) -> None:
    with engine.begin() as db:
        db.exec_driver_sql("BEGIN IMMEDIATE")
        for statement in SCHEMA:
            db.exec_driver_sql(statement)
        add_review_columns(db)
        for table in ("imports", "invoices", "payments", "audit_events"):
            for operation in ("UPDATE", "DELETE"):
                db.exec_driver_sql(f"""
                    CREATE TRIGGER IF NOT EXISTS prevent_{table}_{operation}
                    BEFORE {operation} ON {table}
                    BEGIN
                        SELECT RAISE(ABORT, 'Immutable import data');
                    END
                """)
