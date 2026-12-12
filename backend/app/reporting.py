"""Read-only financial summaries for the dashboard."""

from collections import Counter

from sqlalchemy import Engine

from .reconciliation.service import read_snapshot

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
