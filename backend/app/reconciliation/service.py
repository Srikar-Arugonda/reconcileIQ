from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Engine

from .engine import reconcile
from .models import Invoice, Payment, Settlement


def run_reconciliation(engine: Engine) -> dict:
    with engine.connect() as db:
        # SQLite's legacy driver does not start a snapshot for SELECT by default.
        db.exec_driver_sql("BEGIN")
        revision = db.exec_driver_sql("SELECT coalesce(max(event_id), 0) FROM audit_events").scalar_one()
        as_of = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        invoices = [
            Invoice(row.invoice_id, row.customer_name, date.fromisoformat(row.invoice_date),
                    date.fromisoformat(row.due_date), row.amount_paise)
            for row in db.exec_driver_sql("SELECT * FROM invoices")
        ]
        payments = [
            Payment(row.transaction_id, date.fromisoformat(row.transaction_date),
                    row.amount_paise, row.payer_name, row.description)
            for row in db.exec_driver_sql("SELECT * FROM payments")
        ]
        settlements = tuple(
            Settlement(str(row.settlement_id), row.transaction_id, row.invoice_id)
            for row in db.exec_driver_sql("SELECT * FROM settlements WHERE reversed_at IS NULL")
        )
        rejections = frozenset(
            (row.transaction_id, row.invoice_id)
            for row in db.exec_driver_sql("SELECT transaction_id, invoice_id FROM rejections")
        )

    return {
        "revision": str(revision),
        "as_of": as_of.isoformat(),
        **reconcile(invoices, payments, settlements, rejections, as_of=as_of),
    }
