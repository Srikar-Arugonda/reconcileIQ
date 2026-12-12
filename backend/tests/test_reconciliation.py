from datetime import date, timedelta

import pytest

from app.reconciliation.engine import reconcile
from app.reconciliation.models import Invoice, Payment, Settlement

DUE = date(2026, 12, 10)


def invoice(key="INV-001", amount=10000, due=DUE, issued=DUE - timedelta(days=30)):
    return Invoice(key, "Acme Tech", issued, due, amount)


def payment(key="T", description="INV-001", payer="Tech, ACME", days=0):
    return Payment(key, DUE + timedelta(days=days), 10000, payer, description)


@pytest.mark.parametrize("days,points", [(0, 10), (-1, 9), (10, 0), (11, 0)])
def test_strong_match_breakdown(days, points):
    response = reconcile([invoice()], [payment(days=days)])
    assert response["results"][0]["classification"] == "STRONG_MATCH"
    candidate, = response["suggestions"]
    assert candidate["days_from_due"] == days
    assert candidate["score"] == 90 + points
    assert [signal["points"] for signal in candidate["signals"]] == [40, 30, 20, points]
    assert all(signal["reason"] for signal in candidate["signals"])


@pytest.mark.parametrize("description,payer,expected", [
    (None, None, "UNMATCHED"),
    ("Tech_ACME", None, "NEEDS_REVIEW"),
    ("Acme Tech", "ZZZ", "UNMATCHED"),
    ("INV-0012", None, "UNMATCHED"),
    ("inv-001", None, "UNMATCHED"),
    ("INV-001", None, "NEEDS_REVIEW"),
    ("Pay (INV-001), INV-001", "Acme Tech", "STRONG_MATCH"),
    ("INV-999", "Acme Tech", "NEEDS_REVIEW"),
])
def test_reference_boundaries_and_name_fallback(description, payer, expected):
    data = reconcile([invoice()], [payment(description=description, payer=payer)])
    assert data["results"][0]["classification"] == expected


def test_exact_plausibility_and_inclusive_ambiguity():
    invoices = [invoice("B"), invoice("A", due=DUE + timedelta(days=10))]
    response = reconcile(invoices, [payment(description=None)])
    assert [s["score"] for s in response["suggestions"]] == [70, 60]
    result, = response["results"]
    assert result["classification"] == "AMBIGUOUS"
    assert result["suggested_invoice_id"] is None
    assert response["findings"][0]["invoice_ids"] == ["B", "A"]


def test_ties_and_near_top_competition_are_order_independent():
    invoices = [invoice("B"), invoice("A")]
    payments = [payment("Y", None), payment("X", "B")]
    data = reconcile(invoices, payments)
    assert data == reconcile(invoices[::-1], payments[::-1])
    assert [s["invoice_id"] for s in data["suggestions"]] == ["B", "A", "B"]
    for result in data["results"]:
        assert result["classification"] == "AMBIGUOUS"
        assert "COMPETING_PAYMENTS" in result["reason_codes"]
        assert result["suggested_invoice_id"] is None
    competing, = [f for f in data["findings"] if f["code"] == "COMPETING_PAYMENTS"]
    assert competing["transaction_ids"] == ["X", "Y"]


@pytest.mark.parametrize("amount,code", [(11000, "UNDERPAYMENT"), (9000, "OVERPAYMENT")])
def test_reference_mismatch_blocks_fallback(amount, code):
    data = reconcile([invoice(amount=amount), invoice("OTHER")], [payment()])
    assert data["suggestions"] == []
    finding, = [item for item in data["findings"] if item["transaction_ids"]]
    assert finding["code"] == code
    assert finding["expected_paise"] == str(amount)
    assert finding["received_paise"] == "10000"
    assert finding["difference_paise"] == "1000"


def test_multiple_literal_ids_and_predating():
    invoices = [invoice(), invoice("A.1+", issued=DUE)]
    data = reconcile(invoices, [payment(description="INV-001, A.1+")])
    assert data["suggestions"] == []
    assert data["results"][0]["reason_codes"] == ["MULTIPLE_REFERENCES"]
    data = reconcile(invoices, [payment(description="A.1+", days=-1)])
    assert data["results"][0]["classification"] == "NEEDS_REVIEW"
    assert data["results"][0]["reason_codes"] == ["PREDATES_INVOICE"]


def test_active_settlement_and_pair_specific_suppression():
    invoices = [invoice(), invoice("B"), invoice("C")]
    payments = [payment("1"), payment("2"), payment("3", "B"), payment("4", None)]
    data = reconcile(invoices, payments, (Settlement("7", "1", "INV-001"),),
                     frozenset({("3", "B"), ("4", "B")}))
    assert [r["classification"] for r in data["results"]] == [
        "RECONCILED", "NEEDS_REVIEW", "REJECTED", "NEEDS_REVIEW"
    ]
    assert data["results"][0]["settlement_id"] == "7"
    assert data["results"][1]["reason_codes"] == [
        "POTENTIAL_DUPLICATE_PAYMENT", "SETTLED_REFERENCE"
    ]
    assert [s["invoice_id"] for s in data["suggestions"]] == ["C"]
    assert reconcile([], [payment()])["results"][0]["classification"] == "UNMATCHED"
    assert reconcile(invoices, [])["results"] == []


@pytest.mark.parametrize("receipt,reason", [
    (payment(), "at least 90"),
    (payment(description=None), "60-point review threshold"),
    (payment(payer=None), "below 90"),
    (payment(payer=None, description=None), "No plausible open invoice"),
])
def test_classification_explains_threshold_and_evidence(receipt, reason):
    result, = reconcile([invoice()], [receipt])["results"]
    assert reason in result["classification_reason"]


def test_explanation_uses_final_competing_classification():
    data = reconcile([invoice()], [payment("A"), payment("B")])
    for result in data["results"]:
        assert "Multiple payments claim" in result["classification_reason"]
        assert "no review flags" not in result["classification_reason"]
