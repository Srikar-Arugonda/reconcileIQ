from contextlib import closing
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "reports.sqlite3")) as api:
        yield api


def upload(client, dataset, csv, status=201):
    response = client.post("/api/v1/imports", data={"dataset": dataset},
                           files={"file": ("input.csv", csv, "text/csv")})
    assert response.status_code == status


def summary(client):
    result = client.get("/api/v1/dashboard")
    assert result.status_code == 200
    data = result.json()
    allocated = int(data["total_reconciled_paise"])
    assert allocated + int(data["outstanding_paise"]) == int(data["total_invoiced_paise"])
    assert allocated + int(data["unreconciled_received_paise"]) == int(data["total_received_paise"])
    assert data["transactions_requiring_review"] == sum(
        count for key, count in data["classification_counts"].items() if key != "RECONCILED"
    )
    return data


def test_empty_and_large_balances(client):
    data = summary(client)
    assert data["revision"] == "0"
    assert sum(data["classification_counts"].values()) == 0
    assert data["total_received_paise"] == data["total_invoiced_paise"] == "0"
    assert client.get("/api/v1/audit-events").json()["items"] == []
    upload(client, "payments", """transaction_id,transaction_date,amount,payer_name
A,2020-01-10,92233720368547758.07,Nova
B,2020-01-10,92233720368547758.07,Nova
B,2020-01-10,92233720368547758.07,Nova
""")
    data = summary(client)
    assert data["total_received_paise"] == str(2 * (2**63 - 1))
    assert data["classification_counts"]["UNMATCHED"] == 2
    assert data["transactions_requiring_review"] == 2


def test_demo_approval_and_history_after_restart(tmp_path):
    path = tmp_path / "demo.sqlite3"
    samples = Path(__file__).resolve().parents[2] / "sample_data"
    with TestClient(create_app(path)) as api:
        for dataset in ("invoices", "payments"):
            upload(api, dataset, (samples / f"{dataset}.csv").read_bytes())
        initial = summary(api)
        assert initial["classification_counts"] == dict(
            RECONCILED=0, STRONG_MATCH=1, NEEDS_REVIEW=1, AMBIGUOUS=1, UNMATCHED=1, REJECTED=0,
        )
        assert initial["total_invoiced_paise"] == initial["outstanding_paise"] == "5470000"
        assert initial["total_received_paise"] == "2870000"
        pair = dict(transaction_id="TXN-001", invoice_id="INV-001")
        assert api.post("/api/v1/settlements", json=dict(pair, revision="2", mode="suggested")).status_code == 201
    with TestClient(create_app(path)) as api:
        after = summary(api)
        assert after["total_reconciled_paise"] == "1250000"
        assert after["unreconciled_received_paise"] == "1620000"
        assert after["outstanding_paise"] == "4220000"
        assert after["transactions_requiring_review"] == 3
        assert api.post("/api/v1/settlements/1/reversal", json={"note": "mistake"}).is_success
        assert summary(api) == dict(initial, revision="4")
        assert api.post("/api/v1/rejections", json=dict(pair, revision="4", note="check")).is_success
        upload(api, "payments", "invalid", 422)
        data = summary(api)
        assert data["transactions_requiring_review"] == 4
        assert data["classification_counts"]["REJECTED"] == 1
        events = api.get("/api/v1/audit-events").json()
        assert events["revision"] == data["revision"]
        invalid, rejected, reversed_event, approval, payments, invoices = events["items"]
        assert invalid["import"]["outcome"] == "rejected"
        assert rejected["note"] == "check" and rejected["invoice_id"] == "INV-001"
        assert reversed_event["note"] == "mistake"
        assert approval["evidence"]["score"] == 100
        assert approval["amount_paise"] == reversed_event["amount_paise"] == "1250000"
        assert payments["import"]["counts"]["duplicate"] == 1
        assert invoices["import"]["dataset"] == "invoices"


def test_overdue_competing_receipts_and_failed_import(client, tmp_path):
    today = summary(client)["as_of"]
    upload(client, "invoices", f"""invoice_id,customer_name,amount,invoice_date,due_date
A,Nova,1,2000-01-01,2000-01-02
B,Nova,1,2000-01-01,{today}
""")
    upload(client, "payments", """transaction_id,transaction_date,amount,description
1,2020-02-02,1,A
2,2020-02-02,1,A
""")
    data = summary(client)
    assert data["overdue_invoices"] == 1
    assert data["classification_counts"]["AMBIGUOUS"] == 2
    assert data["transactions_requiring_review"] == 2
    client.post("/api/v1/settlements", json=dict(transaction_id="1", invoice_id="A",
                                                 mode="suggested", revision=data["revision"]))
    assert summary(client)["overdue_invoices"] == 0
    with closing(sqlite3.connect(tmp_path / "reports.sqlite3")) as db:
        db.execute("""CREATE TRIGGER fail_payment BEFORE INSERT ON payments
                      BEGIN SELECT RAISE(ABORT, 'Failure'); END""")
    upload(client, "payments", "transaction_id,transaction_date,amount\n3,2020-01-02,1", 500)
    event = client.get("/api/v1/audit-events").json()["items"][0]
    assert event["import"]["outcome"] == "failed"
    assert event["import"]["counts"]["imported"] == 0
    assert summary(client)["total_received_paise"] == "200"
