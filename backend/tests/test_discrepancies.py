import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.reconciliation.engine import reconcile
from app.reconciliation.models import Invoice, Payment, Settlement


TODAY = date(2026, 12, 10)
YESTERDAY = TODAY - timedelta(days=1)
TOMORROW = TODAY + timedelta(days=1)
AMOUNT = 1_000_000  # INR 10,000 in paise


def invoice(key="INV-1", due=TODAY):
    return Invoice(key, "Nova", YESTERDAY, due, AMOUNT)


def payment(key="P1", reference=None, payer=None, amount=AMOUNT, paid=TODAY):
    return Payment(key, paid, amount, payer, reference)


def findings(data, code):
    return [item for item in data["findings"] if item["code"] == code]


def test_ambiguity_and_multiple_references_have_distinct_evidence():
    data = reconcile(
        [invoice(), invoice("INV-2")],
        [payment(payer="Nova"), payment("P2", "INV-1 and INV-2")],
        as_of=TODAY,
    )
    for code in ("AMBIGUOUS_CANDIDATES", "MULTIPLE_REFERENCES"):
        item, = findings(data, code)
        assert item["invoice_ids"] == ["INV-1", "INV-2"]
    assert [s["transaction_id"] for s in data["suggestions"]] == ["P1", "P1"]
    assert all(r["suggested_invoice_id"] is None for r in data["results"])


def test_shared_reference_and_details_merge_evidence_without_merging_receipts():
    payments = [payment("P2", "INV-1", " NOVA "), payment("P1", "INV-1 INV-1", "Nova")]
    data = reconcile([invoice()], payments, as_of=TODAY)
    duplicate, = findings(data, "POTENTIAL_DUPLICATE_PAYMENT")
    assert duplicate["transaction_ids"] == ["P1", "P2"]
    assert duplicate["invoice_ids"] == ["INV-1"]
    assert "payer name" in duplicate["reason"]
    assert len(data["results"]) == 2
    for result in data["results"]:
        assert result["classification"] == "AMBIGUOUS"
        assert result["reason_codes"] == ["COMPETING_PAYMENTS", "POTENTIAL_DUPLICATE_PAYMENT"]
    assert reconcile([invoice()], payments[::-1], as_of=TODAY) == data


def test_duplicate_details_without_invoice_or_reference():
    payments = [
        payment("A", payer="Nova"), payment("B", payer="nova"),
        payment("C", payer="Nova", paid=YESTERDAY),
        payment("D", payer="Nova", amount=AMOUNT + 1),
        payment("E", payer="Nova Ltd"), payment("F", payer="  "), payment("G"),
    ]
    data = reconcile([], payments, as_of=TODAY)
    duplicate, = findings(data, "POTENTIAL_DUPLICATE_PAYMENT")
    assert duplicate["transaction_ids"] == ["A", "B"]
    assert duplicate["invoice_ids"] == []
    assert all(row["classification"] == "UNMATCHED" for row in data["results"])


def test_overlapping_groups_do_not_imply_a_third_link():
    payments = [
        payment("A", "INV-1", "Nova"),
        payment("B", "INV-1", "Other", AMOUNT - 1),
        payment("C", payer="Other", amount=AMOUNT - 1),
    ]
    data = reconcile([invoice()], payments, as_of=TODAY)
    groups = findings(data, "POTENTIAL_DUPLICATE_PAYMENT")
    assert [item["transaction_ids"] for item in groups] == [["A", "B"], ["B", "C"]]
    assert data["results"][0]["classification"] == "NEEDS_REVIEW"
    assert data["results"][1]["reason_codes"] == ["POTENTIAL_DUPLICATE_PAYMENT", "UNDERPAYMENT"]
    assert data["results"][2]["classification"] == "UNMATCHED"


@pytest.mark.parametrize("received,code", [(900_000, "UNDERPAYMENT"), (1_100_000, "OVERPAYMENT")])
def test_exact_amount_difference_requires_reference(received, code):
    data = reconcile(
        [invoice()],
        [payment(reference="INV-1", amount=received), payment("P2", payer="Nova", amount=received)],
        as_of=TODAY,
    )
    mismatch, = findings(data, code)
    assert mismatch["transaction_ids"] == ["P1"]
    assert mismatch["expected_paise"] == "1000000"
    assert mismatch["received_paise"] == str(received)
    assert mismatch["difference_paise"] == "100000"
    assert data["results"][1]["reason_codes"] == ["NO_ELIGIBLE_MATCH"]
    assert data["suggestions"] == []


def test_due_date_boundary_and_settlement_exclusion():
    invoices = [invoice("Y", YESTERDAY), invoice("T"), invoice("F", TOMORROW), invoice("S", YESTERDAY)]
    data = reconcile(invoices, [payment()], (Settlement("1", "P1", "S"),), as_of=TODAY)
    assert [f["invoice_ids"] for f in findings(data, "OUTSTANDING")] == [["F"], ["T"], ["Y"]]
    assert [f["invoice_ids"] for f in findings(data, "OVERDUE")] == [["Y"]]
    assert all(f["transaction_ids"] == [] for f in data["findings"])
    assert not findings(data, "POTENTIAL_DUPLICATE_PAYMENT")


def test_pre_invoice_flag_is_strict():
    for day, expected in [(YESTERDAY, []), (YESTERDAY - timedelta(days=1), ["PREDATES_INVOICE"])]:
        data = reconcile([invoice()], [payment(reference="INV-1", paid=day)], as_of=TODAY)
        assert data["results"][0]["reason_codes"] == expected


def test_api_recomputes_after_manual_settlement_and_reversal(tmp_path):
    path = tmp_path / "review.sqlite3"
    invoices = "invoice_id,customer_name,invoice_date,due_date,amount\nINV-1,Nova,2020-01-01,2020-01-02,10000"
    payments = ("transaction_id,description,transaction_date,amount\n"
                "A,,2020-01-02,10000\nB,INV-1,2020-01-03,10000")

    with TestClient(create_app(path)) as client, closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        for dataset, csv in [("invoices", invoices), ("payments", payments), ("payments", payments)]:
            response = client.post("/api/v1/imports", data={"dataset": dataset},
                                   files={"file": ("data.csv", csv, "text/csv")})
            assert response.status_code == 201

        def run():
            before = path.read_bytes()
            result = client.post("/api/v1/reconciliations", json={}).json()
            assert path.read_bytes() == before
            assert [row["transaction_id"] for row in result["results"]] == ["A", "B"]
            return result

        original = run()
        assert findings(original, "OVERDUE")
        assert not findings(original, "POTENTIAL_DUPLICATE_PAYMENT")
        # Simulate F04 state changes directly, including a manual match with no reference.
        with db:
            db.execute("""
                INSERT INTO settlements (transaction_id, invoice_id, amount_paise, approved_at)
                VALUES ('A', 'INV-1', 1000000, '2020-01-04T00:00:00Z')
            """)
        active = run()
        assert not findings(active, "OVERDUE")
        assert not findings(active, "OUTSTANDING")
        duplicate, = findings(active, "POTENTIAL_DUPLICATE_PAYMENT")
        assert duplicate["transaction_ids"] == ["A", "B"]
        assert active["results"][0]["classification"] == "RECONCILED"
        assert active["results"][1]["reason_codes"] == [
            "POTENTIAL_DUPLICATE_PAYMENT", "SETTLED_REFERENCE"
        ]
        assert active["suggestions"] == []
        with db:
            db.execute("UPDATE settlements SET reversed_at = '2020-01-05T00:00:00Z'")
        assert run() == original
