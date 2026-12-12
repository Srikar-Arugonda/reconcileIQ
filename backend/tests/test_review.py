import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schema import SCHEMA

API = "/api/v1"
INVOICES = """invoice_id,customer_name,invoice_date,due_date,amount
I1,Nova,2020-01-01,2020-01-10,100
I2,Nova,2020-01-01,2020-01-10,100
I3,X,2020-01-01,2020-01-10,99.99
"""
PAYMENTS = """transaction_id,transaction_date,amount,description
P1,2020-01-10,100,Nova
P2,2020-01-10,100,I1
P3,2020-01-10,100,
"""


@pytest.fixture
def path(tmp_path):
    return tmp_path / "review.sqlite3"


def load(client):
    for dataset, data in [("invoices", INVOICES), ("payments", PAYMENTS)]:
        response = client.post(f"{API}/imports", data={"dataset": dataset},
                               files={"file": ("test.csv", data, "text/csv")})
        assert response.status_code == 201


@pytest.fixture
def client(path):
    with TestClient(create_app(path)) as api:
        load(api)
        yield api


def pair(invoice="I1", transaction="P1", revision="2"):
    return dict(transaction_id=transaction, invoice_id=invoice, revision=revision)


def approve(client, mode="suggested", **kwargs):
    return client.post(f"{API}/settlements", json={**pair(**kwargs), "mode": mode})


def reject(client, **kwargs):
    return client.post(f"{API}/rejections", json={**pair(**kwargs), "note": "Wrong customer"})


def undo(client, key="1"):
    return client.post(f"{API}/settlements/{key}/reversal", json={"note": "Wrong invoice"})


def snapshot(client):
    return client.post(f"{API}/reconciliations", json={}).json()


def items(client, name):
    return client.get(f"{API}/{name}").json()["items"]


def balance(client):
    invoices = items(client, "invoices")
    settlements = items(client, "settlements")
    outstanding = sum(int(i["amount_paise"]) for i in invoices if i["active_settlement_id"] is None)
    reconciled = sum(int(s["amount_paise"]) for s in settlements if s["reversed_at"] is None)
    return outstanding, reconciled


@pytest.mark.parametrize("selected", ["I1", "I2"])
def test_choose_ambiguous_candidate_and_reimport(client, path, selected):
    assert snapshot(client)["results"][0]["classification"] == "AMBIGUOUS"
    assert balance(client) == (29999, 0)
    response = approve(client, invoice=selected)
    assert response.status_code == 201
    result = response.json()
    assert result["revision"] == "3"
    assert result["settlement"]["amount_paise"] == "10000"
    assert result["settlement"]["invoice_id"] == selected
    assert balance(client) == (19999, 10000)
    for invoice in items(client, "invoices"):
        assert invoice["active_settlement_id"] == ("1" if invoice["invoice_id"] == selected else None)
        assert invoice["overdue"] == (invoice["invoice_id"] != selected)
    payment = items(client, "payments")[0]
    assert payment["active_settlement_id"] == "1"
    assert payment["description"] == "Nova"
    load(client)
    assert snapshot(client)["results"][0]["classification"] == "RECONCILED"
    retry = approve(client, invoice=selected)
    assert retry.status_code == 200
    assert retry.json()["revision"] == "5"
    assert items(client, "settlements") == [result["settlement"]]
    with closing(sqlite3.connect(path)) as db:
        evidence, = db.execute("SELECT evidence FROM audit_events WHERE kind='approve'").fetchone()
        assert json.loads(evidence)["invoice_id"] == selected
        assert json.loads(evidence)["score"] == 70


@pytest.mark.parametrize("other", [
    {"invoice": "I2"}, {"transaction": "P2"}, {},
])
def test_simultaneous_approvals(client, other):
    barrier = Barrier(2)

    def submit(options):
        barrier.wait(timeout=5)
        return approve(client, **options)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, [{}, other]))
    assert sorted(r.status_code for r in responses) == ([201, 409] if other else [200, 201])
    assert len(items(client, "settlements")) == 1
    assert snapshot(client)["revision"] == "3"


def test_rejections_restart_manual_override_and_late_undo(client, path):
    assert reject(client).status_code == 201
    assert reject(client).status_code == 200
    assert approve(client, revision="3").json()["error"]["code"] == "NOT_SUGGESTED"
    assert snapshot(client)["results"][0]["suggested_invoice_id"] == "I2"
    assert reject(client, invoice="I2", revision="3").status_code == 201
    with TestClient(create_app(path)) as restarted:
        state = snapshot(restarted)
        assert state["revision"] == "4"
        assert state["results"][0]["classification"] == "REJECTED"
        assert balance(restarted) == (29999, 0)
        assert approve(restarted, "manual", revision="4").status_code == 201
        assert reject(restarted, revision="5").status_code == 409
        reversed_item = undo(restarted).json()["settlement"]
        assert reversed_item["reversed_at"] is not None
        assert balance(restarted) == (29999, 0)
        candidates = [s["invoice_id"] for s in snapshot(restarted)["suggestions"]
                      if s["transaction_id"] == "P1"]
        assert candidates == ["I1"]
        assert approve(restarted, revision="6").status_code == 201
        assert undo(restarted).json() == {"revision": "7", "settlement": reversed_item}
        assert items(restarted, "payments")[0]["active_settlement_id"] == "2"
        assert balance(restarted) == (19999, 10000)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("""
            SELECT kind, previous_state, note FROM audit_events
            WHERE kind != 'import' ORDER BY event_id
        """).fetchall() == [
            ("reject", "eligible", "Wrong customer"), ("reject", "eligible", "Wrong customer"),
            ("approve", "rejected", None), ("reverse", "active", "Wrong invoice"),
            ("approve", "eligible", None),
        ]


def test_manual_match_requires_equal_amount_and_no_active_allocation(client):
    assert approve(client, transaction="P3").status_code == 409
    assert reject(client, transaction="P3").status_code == 409
    mismatch = approve(client, "manual", invoice="I3")
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "AMOUNT_MISMATCH"
    assert approve(client, "manual", transaction="P3").status_code == 201
    for response in (approve(client, revision="3"), approve(client, "manual", transaction="P3",
                                                           invoice="I2", revision="3")):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "ALREADY_SETTLED"
    assert snapshot(client)["revision"] == "3"


def test_stale_missing_and_forged_reviews(client):
    assert approve(client, invoice="missing").status_code == 404
    assert reject(client, transaction="missing").status_code == 404
    assert undo(client).status_code == 404
    for invalid in [pair(), dict(pair(), mode="automatic"), dict(pair(), mode="manual", score=100)]:
        assert client.post(f"{API}/settlements", json=invalid).status_code == 422
    load(client)
    for response in (approve(client), approve(client, "manual"), reject(client)):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "STALE_REVIEW"
        assert response.json()["revision"] == "4"
    assert balance(client) == (29999, 0)
    assert snapshot(client)["revision"] == "4"


@pytest.mark.parametrize("action", ["approve", "reject", "reverse"])
def test_audit_failure_rolls_back_whole_decision(client, path, action):
    if action == "approve":
        assert reject(client).status_code == 201
    if action == "reverse":
        assert approve(client).status_code == 201
    before = snapshot(client)
    history = items(client, "settlements")
    with closing(sqlite3.connect(path)) as db:
        db.execute("""
            CREATE TRIGGER fail_decisions BEFORE INSERT ON audit_events
            BEGIN SELECT RAISE(ABORT, 'test failure'); END
        """)
    if action == "reverse":
        response = undo(client)
    elif action == "approve":
        response = approve(client, "manual", revision="3")
    else:
        response = reject(client)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "AUDIT_FAILED"
    assert snapshot(client) == before
    assert items(client, "settlements") == history


def test_existing_import_history_survives_upgrade(path):
    # Reproduce the original import-only schema with an existing event revision.
    with closing(sqlite3.connect(path)) as db:
        db.execute(next(sql for sql in SCHEMA if "CREATE TABLE IF NOT EXISTS imports" in sql))
        db.executescript("""
            INSERT INTO imports VALUES (1, 'previous.csv', 'payments', 'rejected', 1, 0, 0, 1, 0, 0);
            CREATE TABLE audit_events (
                event_id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, actor TEXT NOT NULL,
                kind TEXT NOT NULL, import_id INTEGER UNIQUE REFERENCES imports(import_id),
                previous_state TEXT, new_state TEXT NOT NULL,
                CHECK (kind != 'import' OR import_id IS NOT NULL)
            ) STRICT;
            INSERT INTO audit_events VALUES
                (1, '2020-01-01T00:00:00Z', 'local_user', 'import', 1, NULL, 'rejected');
            CREATE TRIGGER prevent_audit_events_UPDATE BEFORE UPDATE ON audit_events
            BEGIN SELECT RAISE(ABORT, 'Immutable import data'); END;
        """)
    with TestClient(create_app(path)) as api:
        load(api)
        assert approve(api, revision="3").status_code == 201
    with TestClient(create_app(path)) as api:
        assert snapshot(api)["revision"] == "4"
        assert undo(api).status_code == 200
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT event_id, kind FROM audit_events ORDER BY event_id").fetchall() == [
            (1, "import"), (2, "import"), (3, "import"), (4, "approve"), (5, "reverse")
        ]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
