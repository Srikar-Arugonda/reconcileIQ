import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

URL = "/api/v1/reconciliations"
INVOICES = """invoice_id,customer_name,invoice_date,due_date,amount
INV-001,Acme Technologies,2026-12-01,2026-12-05,12500.00
INV-002,GreenLeaf Solutions,2026-12-01,2026-12-07,8200.00
INV-003,Nova Systems,2026-12-01,2026-12-08,5000.00
INV-004,Nova Systems,2026-12-01,2026-12-09,5000.00
INV-005,BlueSky Digital,2026-12-01,2026-12-10,24000.00
"""
PAYMENTS = """transaction_id,description,amount,transaction_date
TXN-001,ACME TECHNOLOGIES INV-001,12500.00,2026-12-05
TXN-002,GREENLEAF SOLUTIONS,8200.00,2026-12-09
TXN-003,NOVA SYSTEMS,5000.00,2026-12-09
TXN-004,RAHUL TRANSFER,3000.00,2026-12-10
TXN-001,ACME TECHNOLOGIES INV-001,12500.00,2026-12-05
"""


def load_demo(client):
    for dataset, csv in [("invoices", INVOICES), ("payments", PAYMENTS)]:
        response = client.post("/api/v1/imports", data={"dataset": dataset},
                               files={"file": ("demo.csv", csv, "text/csv")})
        assert response.status_code == 201


def test_demo_and_reruns_are_read_only(tmp_path):
    path = tmp_path / "demo.sqlite3"
    with TestClient(create_app(path)) as client:
        assert client.post(URL, json={"approve": True}).status_code == 422
        assert client.post(URL, json={}).json()["results"] == []
        load_demo(client)
        before = path.read_bytes()
        response = client.post(URL, json={})
        assert response.status_code == 200
        data = response.json()
        assert data["revision"] == "2"
        assert [r["classification"] for r in data["results"]] == [
            "STRONG_MATCH", "NEEDS_REVIEW", "AMBIGUOUS", "UNMATCHED"
        ]
        assert [s["score"] for s in data["suggestions"]] == [100, 68, 70, 69]
        assert client.post(URL, json={}).json() == data
        assert path.read_bytes() == before


def test_persisted_decisions_and_constraints(tmp_path):
    path = tmp_path / "decisions.sqlite3"
    with TestClient(create_app(path)) as client:
        load_demo(client)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            INSERT INTO payments VALUES ('OTHER', '2026-12-10', NULL, NULL, 500000, 2);
            INSERT INTO rejections VALUES ('TXN-001', 'INV-001');
        """)
        insert = """INSERT INTO settlements (transaction_id, invoice_id, amount_paise, approved_at)
                    VALUES (?, ?, 500000, '2026-12-10T00:00:00Z')"""
        db.execute(insert, ("TXN-003", "INV-003"))
        for pair in [("TXN-003", "INV-004"), ("OTHER", "INV-003"),
                     ("TXN-002", "INV-004"), ("OTHER", "INV-002")]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(insert, pair)
        db.commit()

    with TestClient(create_app(path)) as client:
        before = path.read_bytes()
        results = client.post(URL, json={}).json()["results"]
        assert {r["transaction_id"]: r["classification"] for r in results} == {
            "OTHER": "UNMATCHED", "TXN-001": "REJECTED", "TXN-002": "NEEDS_REVIEW",
            "TXN-003": "RECONCILED", "TXN-004": "UNMATCHED",
        }
        assert path.read_bytes() == before
