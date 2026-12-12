from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .discrepancies import duplicate_findings, invoice_findings
from .models import Invoice, Payment, Settlement
from .scoring import normalize, reference_pattern, score_candidate


MIN_PLAUSIBLE = 60
MIN_STRONG = 90


@dataclass
class Review:
    transaction_id: str
    referenced: bool = False
    classification: str = "NEEDS_REVIEW"
    candidates: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    settlement: Settlement | None = None

    def flag(self, code: str, ids: list[str], reason: str, **details) -> None:
        self.findings.append(dict(
            code=code, invoice_ids=ids, transaction_ids=[self.transaction_id],
            reason=reason, **details,
        ))

    def classification_reason(self) -> str:
        if self.settlement:
            return "An active user approval links this payment to an invoice."
        if self.classification == "STRONG_MATCH":
            return f"Exact reference and amount, score of at least {MIN_STRONG}, and no review flags."
        if self.findings:
            return " ".join(dict.fromkeys(item["reason"] for item in self.findings))
        if not self.referenced:
            return f"No known invoice reference. The score meets the {MIN_PLAUSIBLE}-point review threshold."
        return f"Exact reference and amount, but the score is below {MIN_STRONG} for a strong match."

    def result(self) -> dict:
        suggested = None
        if self.candidates and self.classification != "AMBIGUOUS":
            suggested = self.candidates[0]["invoice_id"]
        return dict(
            transaction_id=self.transaction_id,
            classification=self.classification,
            classification_reason=self.classification_reason(),
            suggested_invoice_id=suggested,
            settlement_id=self.settlement.settlement_id if self.settlement else None,
            reason_codes=sorted({finding["code"] for finding in self.findings}),
        )


class Matcher:
    def __init__(self, invoices, settlements, rejections):
        self.invoices = {invoice.invoice_id: invoice for invoice in invoices}
        self.pattern = reference_pattern(self.invoices)
        self.approved = {item.transaction_id: item for item in settlements}
        self.settled = {item.invoice_id for item in settlements}
        self.rejections = rejections
        self.by_amount = defaultdict(list)
        for invoice in invoices:
            if invoice.invoice_id not in self.settled:
                self.by_amount[invoice.amount_paise].append(invoice)

    def referenced_candidates(self, payment, references, review):
        if len(references) > 1:
            review.flag("MULTIPLE_REFERENCES", references, "Several invoice IDs appear in the description.")
            return []
        invoice = self.invoices[references[0]]
        if invoice.invoice_id in self.settled:
            review.flag("SETTLED_REFERENCE", references, "The referenced invoice is already settled.")
        difference = payment.amount_paise - invoice.amount_paise
        if difference:
            review.flag(
                "UNDERPAYMENT" if difference < 0 else "OVERPAYMENT",
                references,
                "Payment is below invoice amount." if difference < 0 else "Payment exceeds invoice amount.",
                expected_paise=str(invoice.amount_paise),
                received_paise=str(payment.amount_paise),
                difference_paise=str(abs(difference)),
            )
        return [] if review.findings else [invoice]

    def references(self, payment: Payment) -> list[str]:
        if not self.pattern:
            return []
        return sorted(set(self.pattern.findall(payment.description or "")))

    def review(self, payment: Payment, references: list[str]) -> Review:
        review = Review(payment.transaction_id, referenced=bool(references))
        if payment.transaction_id in self.approved:
            review.classification = "RECONCILED"
            review.settlement = self.approved[payment.transaction_id]
            return review

        if references:
            pool = self.referenced_candidates(payment, references, review)
            if not pool:
                return review
        else:
            pool = self.by_amount.get(payment.amount_paise, [])

        text = payment.payer_name or payment.description or ""
        payer = normalize(self.pattern.sub(" ", text) if self.pattern else text)
        suppressed = []
        for invoice in pool:
            candidate = score_candidate(payment, invoice, payer, bool(references))
            if not references and candidate["score"] < MIN_PLAUSIBLE:
                continue
            if (payment.transaction_id, invoice.invoice_id) in self.rejections:
                suppressed.append(invoice.invoice_id)
                continue
            review.candidates.append(candidate)
            if payment.transaction_date < invoice.invoice_date:
                review.flag("PREDATES_INVOICE", [invoice.invoice_id], "Payment precedes invoice date.")

        if not review.candidates:
            if suppressed:
                review.classification = "REJECTED"
                review.flag("REJECTED", sorted(suppressed), "All plausible pairs were rejected.")
            else:
                review.classification = "UNMATCHED"
                review.flag("NO_ELIGIBLE_MATCH", [], "No plausible open invoice found.")
            return review

        review.candidates.sort(key=lambda item: (-item["score"], item["invoice_id"]))
        review.findings.sort(key=lambda item: item["invoice_ids"])
        if references and review.candidates[0]["score"] >= MIN_STRONG and not review.findings:
            review.classification = "STRONG_MATCH"
        return review


def reconcile(
    invoices: list[Invoice],
    payments: list[Payment],
    settlements: tuple[Settlement, ...] = (),
    rejections: frozenset[tuple[str, str]] = frozenset(),
    *,
    as_of: date | None = None,
) -> dict:
    """Rank each payment first, then detect shared claims without allocating funds."""
    matcher = Matcher(invoices, settlements, rejections)
    if as_of is None:
        as_of = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    references = {p.transaction_id: matcher.references(p) for p in payments}
    reviews = [
        matcher.review(payment, references[payment.transaction_id])
        for payment in sorted(payments, key=lambda item: item.transaction_id)
    ]
    claims = defaultdict(list)
    for review in reviews:
        if not review.candidates:
            continue
        cutoff = review.candidates[0]["score"] - 10
        near = [item["invoice_id"] for item in review.candidates if item["score"] >= cutoff]
        if len(near) > 1:
            review.classification = "AMBIGUOUS"
            review.flag("AMBIGUOUS_CANDIDATES", near, "Multiple invoices within 10 points of the top score.")
        for invoice_id in near:
            claims[invoice_id].append(review)

    findings = [item for review in reviews for item in review.findings]
    for invoice_id, competitors in claims.items():
        if len(competitors) < 2:
            continue
        finding = dict(
            code="COMPETING_PAYMENTS",
            invoice_ids=[invoice_id],
            transaction_ids=[review.transaction_id for review in competitors],
            reason="Multiple payments claim the same invoice.",
        )
        findings.append(finding)
        for review in competitors:
            review.classification = "AMBIGUOUS"
            review.findings.append(finding)

    by_transaction = {review.transaction_id: review for review in reviews}
    for finding in duplicate_findings(payments, references, settlements):
        findings.append(finding)
        for transaction_id in finding["transaction_ids"]:
            review = by_transaction[transaction_id]
            review.findings.append(finding)
            if review.classification == "STRONG_MATCH":
                review.classification = "NEEDS_REVIEW"

    findings.extend(invoice_findings(invoices, matcher.settled, as_of))
    return dict(
        results=[review.result() for review in reviews],
        suggestions=[item for review in reviews for item in review.candidates],
        findings=findings,
    )
