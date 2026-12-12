"""Derive current invoice and cross-payment findings from one snapshot."""

from collections import defaultdict
from collections.abc import Iterator
from datetime import date

from .models import Invoice, Payment, Settlement


def invoice_findings(
    invoices: list[Invoice], settled: set[str], as_of: date
) -> Iterator[dict]:
    for invoice in sorted(invoices, key=lambda item: item.invoice_id):
        if invoice.invoice_id in settled:
            continue
        yield dict(
            code="OUTSTANDING",
            invoice_ids=[invoice.invoice_id],
            transaction_ids=[],
            reason="Invoice has no active settlement.",
        )
        if invoice.due_date < as_of:
            yield dict(
                code="OVERDUE",
                invoice_ids=[invoice.invoice_id],
                transaction_ids=[],
                reason=f"Invoice was due on {invoice.due_date}, before {as_of}.",
            )


def duplicate_findings(
    payments: list[Payment],
    references: dict[str, list[str]],
    settlements: tuple[Settlement, ...],
) -> Iterator[dict]:
    """Group distinct payments by exact evidence, including already allocated receipts."""
    by_reference = defaultdict(set)
    by_details = defaultdict(set)
    for payment in payments:
        for invoice_id in references[payment.transaction_id]:
            by_reference[invoice_id].add(payment.transaction_id)
        payer = (payment.payer_name or "").strip().casefold()
        if payer:
            key = (payment.transaction_date, payment.amount_paise, payer)
            by_details[key].add(payment.transaction_id)

    # A manual settlement can have no reference in its own bank description.
    for settlement in settlements:
        by_reference[settlement.invoice_id].add(settlement.transaction_id)

    # Combine evidence only for identical groups. Overlap alone is not transitive.
    groups = defaultdict(list)
    for invoice_id, ids in by_reference.items():
        if len(ids) > 1:
            groups[tuple(sorted(ids))].append(invoice_id)
    same_details = {tuple(sorted(ids)) for ids in by_details.values() if len(ids) > 1}
    for ids in sorted(groups.keys() | same_details):
        invoices = sorted(groups[ids])
        reasons = []
        if invoices:
            reasons.append("Distinct payments reference or settle the same invoice.")
        if ids in same_details:
            reasons.append("Payments share the same date, amount and payer name.")
        yield dict(
            code="POTENTIAL_DUPLICATE_PAYMENT",
            invoice_ids=invoices,
            transaction_ids=list(ids),
            reason=" ".join(reasons),
        )
