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
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            INSERT INTO settlements (invoice_id, transaction_id, amount_paise, approved_at)
            VALUES ('001', '001', 1250099, '2026-01-10T00:00:00Z');
        """)
    for dataset, content in [("payments", PAYMENT), ("invoices", INVOICE)]:
        assert upload(client, content, dataset)["counts"]["imported"] == 0
    assert query(path, "SELECT * FROM settlements") == [
        (1, "001", "001", 1250099, "2026-01-10T00:00:00Z", None)
    ]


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


def test_quote_errors_preserve_later_diagnostics_and_rollback(client, path):
    csv = ('transaction_id,transaction_date,amount,description\r\n'
           'P1,2026-05-01,1,"ordinary, ""quoted""\r\ntext"\r\n'
           'P2,2026-05-01,2,bad"quote\r\n'
           'P3,2026-05-01,3,"a"x\r\n'
           'P4,2026-02-30,-5,bad\r\n')
    result = upload(client, csv, status=422)
    assert [(e["row"], e["code"]) for e in result["error"]["details"]] == [
        (4, "INVALID_CSV"), (5, "INVALID_CSV"), (6, "INVALID_DATE"), (6, "INVALID_AMOUNT")]
    assert result["counts"] == dict(total=4, valid=1, duplicate=0, invalid=3, conflict=0, imported=0)
    assert query(path, "SELECT * FROM payments") == []
    assert query(path, "SELECT new_state FROM audit_events") == [("rejected",)]


def test_escaped_quotes_and_multiline_field(client, path):
    csv = ('description,transaction_id,transaction_date,amount\n'
           '"a ""quoted"",\nline","P""1",2026-01-01,1')
    assert upload(client, csv)["counts"]["imported"] == 1
    assert query(path, "SELECT transaction_id, description FROM payments") == [
        ('P"1', 'a "quoted",\nline')]


def test_csv_limits_are_inclusive_and_audited(client, path):
    from app.csv_validation import MAX_FIELD_CHARS, MAX_UPLOAD_BYTES

    csv = 'transaction_id,transaction_date,amount,description\nP,2026-01-01,1,'
    boundary = csv + '₹' * MAX_FIELD_CHARS
    assert upload(client, boundary)["counts"]["imported"] == 1
    field = upload(client, boundary + 'x\nQ,2026-01-01,0,x', status=422)
    assert [e["code"] for e in field["error"]["details"]] == ["FIELD_TOO_LONG", "INVALID_AMOUNT"]
    row = 'Q,2026-01-01,1,' + 'x' * (1024 * 1024 - 100)
    content = csv.splitlines()[0] + '\n' + (row + '\n') * 10
    content += ' ' * (MAX_UPLOAD_BYTES - len(content))
    assert upload(client, content)["counts"]["imported"] == 1
    large = upload(client, content + 'x', status=422)
    assert large["error"]["details"][0]["code"] == "FILE_TOO_LARGE"
    assert large["counts"]["imported"] == 0
    assert query(path, "SELECT new_state FROM audit_events ORDER BY event_id") == [
        ("accepted",), ("rejected",), ("accepted",), ("rejected",)]


@pytest.mark.parametrize("release_lock", [True, False])
def test_locked_import_retries_only_audit(path, monkeypatch, release_lock):
    from sqlalchemy import event

    from app.database import create_database

    engine = create_database(path)
    monkeypatch.setattr("app.main.create_database", lambda _: engine)
    with TestClient(create_app(path)) as api, closing(sqlite3.connect(path, check_same_thread=False)) as writer:
        writer.execute("BEGIN IMMEDIATE")

        @event.listens_for(engine, "checkout")
        def short_timeout(connection, *_):
            connection.execute("PRAGMA busy_timeout = 10")

        @event.listens_for(engine, "handle_error")
        def release_after_contention(context):
            if release_lock and context.statement == "BEGIN IMMEDIATE":
                writer.rollback()

        result = upload(api, PAYMENT, status=503 if release_lock else 500)
        assert query(path, "SELECT * FROM payments") == []
        if release_lock:
            assert result["error"]["code"] == "DATABASE_BUSY"
            assert result["counts"]["imported"] == 0
            assert query(path, "SELECT new_state FROM audit_events") == [("failed",)]
        else:
            assert result["error"]["code"] == "AUDIT_FAILED"
            assert query(path, "SELECT * FROM imports") == []
            assert query(path, "SELECT * FROM audit_events") == []


@pytest.mark.parametrize("endpoint", ["settlements", "rejections", "reconciliations", "imports"])
def test_malformed_body_uses_error_envelope(client, endpoint):
    media = "multipart/form-data" if endpoint == "imports" else "application/json"
    response = client.post(f"/api/v1/{endpoint}", content="{", headers={"Content-Type": media})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "MALFORMED_REQUEST"
    assert error["details"] == []
    assert error["message"]


def test_structural_errors_preserve_readable_fields_and_count_rows_once(client, path):
    csv = ('transaction_id,transaction_date,amount,description\n'
           'GOOD,2026-01-01,1,test\n'
           'BAD,2026-02-30,-5,bad"quote\n'
           'D2,2026-02-30,-6,error,extra\n'
           'D3,2026-02-30,-7,"bad"x\n'
           'D4,2026-02-30,-8,with\x00null\n'
           'D5,2026-02-30,-9\n')
    result = upload(client, csv, status=422)
    assert result["counts"] == dict(total=6, valid=1, duplicate=0, invalid=5, conflict=0, imported=0)
    errors = result["error"]["details"]
    for line, key in enumerate(["BAD", "D2", "D3", "D4", "D5"], 3):
        affected = [e for e in errors if e["row"] == line]
        assert [e["code"] for e in affected] == ["INVALID_CSV", "INVALID_DATE", "INVALID_AMOUNT"]
        assert all(e["identifier"] == key for e in affected)
    assert query(path, "SELECT * FROM payments") == []
    assert query(path, "SELECT new_state FROM audit_events") == [("rejected",)]


def test_bad_fields_reordered_headers_and_multiline_recovery(client, path):
    csv = ('description,payer_name,amount,transaction_id,transaction_date\r\n'
           '"bad"suffix,"two\r\nlines",-1,001,2025-02-29\r\n'
           'wrong"quote,"bad"x,-2,002,2025-01-01\r\n'
           'ok,ok,0,003,2025-01-01\r\n'
           'ok,ok,1,004,2025-01-01')
    result = upload(client, csv, status=422)
    assert [(e["row"], e["identifier"], e["field"]) for e in result["error"]["details"]] == [
        (2, "001", "description"), (2, "001", "transaction_date"), (2, "001", "amount"),
        (4, "002", "description"), (4, "002", "payer_name"), (4, "002", "amount"),
        (5, "003", "amount"),
    ]
    assert result["counts"] == dict(total=4, valid=1, duplicate=0, invalid=3, conflict=0, imported=0)
    assert query(path, "SELECT * FROM payments") == []


def test_unterminated_quote_keeps_prefix_diagnostics_without_guessing_rows(client):
    csv = ('transaction_id,transaction_date,amount,description\n'
           'A,2026-02-30,-1,"unfinished\nB,2026-01-01,-2,part of description')
    result = upload(client, csv, status=422)
    assert result["counts"]["total"] is None
    assert result["counts"]["imported"] == 0
    assert [(e["row"], e["identifier"], e["code"]) for e in result["error"]["details"]] == [
        (2, "A", "INVALID_CSV"), (2, "A", "INVALID_DATE"), (2, "A", "INVALID_AMOUNT")]


def test_unusable_headers_do_not_hide_unambiguous_fields(client):
    csv = 'transaction_id,amount,amount,currency\nT1,0,1,USD\n'
    result = upload(client, csv, status=422)
    assert [(e["row"], e["field"], e["code"]) for e in result["error"]["details"]] == [
        (1, "transaction_date", "MISSING_HEADER"), (1, "amount", "INVALID_CSV"),
        (2, "currency", "UNSUPPORTED_CURRENCY")]
    assert result["counts"]["total"] is None
    assert result["counts"]["imported"] == 0


def test_malformed_rows_never_participate_in_duplicate_classification(client):
    csv = ('transaction_id,transaction_date,amount,description\n'
           'X,2026-01-01,1,ok\nX,2026-01-01,2,bad"quote\nX,2026-01-01,1,ok')
    result = upload(client, csv, status=422)
    assert result["counts"] == dict(total=3, valid=1, duplicate=1, invalid=1, conflict=0, imported=0)
