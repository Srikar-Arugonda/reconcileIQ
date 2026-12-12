import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

INVOICES = "invoice_id,customer_name,invoice_date,due_date,amount\n"
INVOICE = INVOICES + '001,"Acme, Ltd",2026-01-01,2026-01-31,12500.99\n'
PAYMENTS = "transaction_id,transaction_date,amount\n"
PAYMENT = PAYMENTS + "001,2026-01-10,12500.99\n"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "ingestion.sqlite3"


@pytest.fixture
def client(path):
    with TestClient(create_app(path)) as api:
        yield api


def upload(client, csv, dataset="payments", status=201):
    response = client.post("/api/v1/imports", data={"dataset": dataset},
                           files={"file": ("test.csv", csv, "text/csv")})
    assert response.status_code == status, response.text
    return response.json()


def query(path, statement):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(statement).fetchall()


def test_both_datasets_and_restart(path):
    with TestClient(create_app(path)) as api:
        invoice = upload(api, INVOICE, "invoices")
        payment = upload(api, PAYMENT)
        assert invoice["revision"] == "1"
        assert payment["import_id"] == "2"

    with TestClient(create_app(path)) as api:
        result = upload(api, PAYMENT)
        assert result["counts"]["duplicate"] == 1
        assert result["counts"]["imported"] == 0
    assert query(path, "SELECT invoice_id, customer_name, amount_paise FROM invoices") == [
        ("001", "Acme, Ltd", 1250099)]
    assert query(path, "SELECT transaction_id, payer_name, description, amount_paise FROM payments") == [
        ("001", None, None, 1250099)]
    assert query(path, "SELECT imported_rows FROM imports ORDER BY import_id") == [(1,), (1,), (0,)]
    assert query(path, "SELECT count(*) FROM audit_events WHERE kind='import'") == [(3,)]


def test_normalization_and_distinct_ids(client, path):
    csv = ('\ufeffdescription,amount,transaction_date,transaction_id,currency,other\r\n'
           '" Name, Ltd ",1,2024-02-29, A ,INR,x\r\n'
           '\r\n"Name, Ltd",1.00,2024-02-29,A,,y\r\n'
           '"Name, Ltd",1.0,2024-02-29,a,INR,x\r\n')
    assert upload(client, csv)["counts"] == dict(
        total=3, valid=2, duplicate=1, invalid=0, conflict=0, imported=2)
    assert query(path, "SELECT transaction_id, description FROM payments ORDER BY transaction_id") == [
        ("A", "Name, Ltd"), ("a", "Name, Ltd")]


def test_mixed_batch_reports_physical_lines_and_commits_only_history(client, path):
    csv = ('transaction_id,transaction_date,amount,description\n'
           'T1,2026-01-01,1,"first\nsecond"\n\n'
           'T2,2026-02-29,0,bad\n'
           ',2026-01-03,1,blank id\n'
           'T3,2026-01-04,1,extra,column\n')
    result = upload(client, csv, status=422)
    assert [(e["row"], e["field"]) for e in result["error"]["details"]] == [
        (5, "transaction_date"), (5, "amount"), (6, "transaction_id"), (7, None)]
    assert result["counts"] == dict(total=4, valid=1, duplicate=0, invalid=3, conflict=0, imported=0)
    assert query(path, "SELECT * FROM payments") == []
    assert query(path, "SELECT outcome, new_state FROM imports JOIN audit_events USING(import_id)") == [
        ("rejected", "rejected")]


def test_conflicts_in_file_and_database(client, path):
    upload(client, PAYMENT)
    csv = PAYMENT + "001,2026-01-10,99\nB,2026-01-01,1\nB,2026-01-01,2\nC,2026-01-01,3"
    result = upload(client, csv, status=422)
    assert result["counts"] == dict(total=5, valid=1, duplicate=0, invalid=4, conflict=4, imported=0)
    assert [e["identifier"] for e in result["error"]["details"]] == ["001", "001", "B", "B"]
    assert query(path, "SELECT transaction_id, amount_paise FROM payments") == [("001", 1250099)]
    changed = INVOICE.replace("Acme", "Other")
    upload(client, INVOICE, "invoices")
    assert upload(client, changed, "invoices", 422)["counts"]["conflict"] == 1


@pytest.mark.parametrize("invalid", [
    "", INVOICES, b"\xff", INVOICE.replace("invoice_date", "issued"),
    INVOICE.replace("customer_name", "customer_name,amount"),
    INVOICE.replace("2026-01-01", "2026-02-01"),
    INVOICE.replace("2026-01-01", "20260101"),
    INVOICE.replace("2026-01-01", ""),
    INVOICE.replace('"Acme, Ltd"', " "),
    INVOICE + '002,"unterminated',
    INVOICES.rstrip() + ",currency\n002,A,2026-01-01,2026-01-01,1,USD",
])
def test_invalid_invoice_file(client, path, invalid):
    result = upload(client, invalid, "invoices", 422)
    assert result["error"]["details"]
    assert result["counts"]["imported"] == 0
    assert query(path, "SELECT * FROM invoices") == []


@pytest.mark.parametrize("amount", [
    "0", "-1", "NaN", "Infinity", "1.000", "1e2", "₹2", "1,000", "92233720368547758.08",
])
def test_invalid_money(client, amount):
    result = upload(client, PAYMENTS + f'T,2026-01-01,"{amount}"', status=422)
    assert result["error"]["details"][0]["code"] == "INVALID_AMOUNT"


def test_simultaneous_imports(client, path):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: upload(client, PAYMENT), range(2)))
    assert sorted(item["counts"]["imported"] for item in results) == [0, 1]
    assert query(path, "SELECT COUNT(*) FROM payments") == [(1,)]


def test_repeat_import_preserves_active_association(client, path):
    upload(client, INVOICE, "invoices")
    upload(client, PAYMENT)
    # A test-only active link stands in for F04.
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE settlements (
                invoice_id TEXT REFERENCES invoices(invoice_id),
                transaction_id TEXT REFERENCES payments(transaction_id),
                reversed_at TEXT
            );
            INSERT INTO settlements VALUES ('001', '001', NULL);
        """)
    for dataset, content in [("payments", PAYMENT), ("invoices", INVOICE)]:
        assert upload(client, content, dataset)["counts"]["imported"] == 0
    assert query(path, "SELECT * FROM settlements") == [("001", "001", None)]


def test_audit_failure_rolls_back_import(client, path):
    query(path, """
        CREATE TRIGGER fail_accepted BEFORE INSERT ON audit_events
        WHEN NEW.new_state = 'accepted' BEGIN SELECT RAISE(ABORT, 'test failure'); END
    """)
    result = upload(client, PAYMENT, status=500)
    assert result["outcome"] == "failed"
    assert result["counts"]["imported"] == 0
    assert query(path, "SELECT * FROM payments") == []
    assert query(path, "SELECT outcome FROM imports") == [("failed",)]
    assert query(path, "SELECT new_state FROM audit_events") == [("failed",)]


def test_invalid_upload_envelope_is_not_an_import_attempt(client, path):
    endpoint = "/api/v1/imports"
    files = [("file", ("test.csv", PAYMENT, "text/csv"))]
    multiple = client.post(endpoint, data={"dataset": "payments"}, files=files * 2)
    unknown = client.post(endpoint, data={"dataset": "other"}, files=files)
    for response in (multiple, unknown):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert client.post(endpoint, json={}).status_code == 415
    assert query(path, "SELECT * FROM imports") == []


def test_maximum_paise_and_immutable_history(client, path):
    upload(client, PAYMENTS + "T,2026-01-01,92233720368547758.07")
    assert query(path, "SELECT amount_paise FROM payments") == [(2**63 - 1,)]
    for table in ("payments", "imports", "audit_events"):
        with pytest.raises(sqlite3.IntegrityError):
            query(path, f"DELETE FROM {table}")


def test_partial_write_rolls_back_all_rows(client, path):
    query(path, """
        CREATE TRIGGER fail_second BEFORE INSERT ON payments
        WHEN NEW.transaction_id = '002' BEGIN SELECT RAISE(ABORT, 'test failure'); END
    """)
    result = upload(client, PAYMENT + "002,2026-01-02,2", status=500)
    assert result["error"]["code"] == "WRITE_FAILED"
    assert query(path, "SELECT * FROM payments") == []
    assert query(path, "SELECT outcome, imported_rows FROM imports") == [("failed", 0)]
