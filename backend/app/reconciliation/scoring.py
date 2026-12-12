import re
from collections.abc import Iterable

from rapidfuzz.fuzz import token_sort_ratio

from .models import Invoice, Payment


def reference_pattern(ids: Iterable[str]) -> re.Pattern | None:
    # Match longer literal IDs first when one ID is a prefix of another.
    alternatives = "|".join(re.escape(key) for key in sorted(ids, key=len, reverse=True))
    if not alternatives:
        return None
    return re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])")


def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def score_candidate(
    payment: Payment, invoice: Invoice, payer: str, referenced: bool
) -> dict:
    customer = normalize(invoice.customer_name)
    similarity = token_sort_ratio(customer, payer) if customer and payer else 0
    days = (payment.transaction_date - invoice.due_date).days
    date_points = max(0, 10 - abs(days))
    source = "payer name" if payment.payer_name else "description"
    name_reason = (
        f"Customer compared with {source} using token sort similarity"
        if customer and payer else "No comparable name text"
    )
    date_reason = "Payment on due date"
    if days:
        direction = "before" if days < 0 else "after"
        date_reason = f"Payment {abs(days)} days {direction} due date"
    signals = [
        dict(name="amount", points=40, reason="Exact amount in paise"),
        dict(
            name="reference",
            points=30 if referenced else 0,
            reason="Exact invoice reference" if referenced else "No known invoice reference",
        ),
        dict(name="customer_name", points=similarity * 0.20, reason=name_reason),
        dict(name="date", points=date_points, reason=date_reason),
    ]
    return dict(
        transaction_id=payment.transaction_id,
        invoice_id=invoice.invoice_id,
        score=sum(signal["points"] for signal in signals),
        name_similarity=similarity,
        days_from_due=days,
        signals=signals,
    )
