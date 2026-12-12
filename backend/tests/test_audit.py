import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

API = "/api/v1"
FEED = f"{API}/audit-events"
INVOICES = """invoice_id,customer_name,invoice_date,due_date,amount
I1,Nova,2020-01-01,2020-01-10,100.01
"""
PAYMENTS = """transaction_id,transaction_date,amount,description
P1,2020-01-10,100.01,Nova I1
P2,2020-01-10,100.01,private bank text
"""
PAIR = {"transaction_id": "P1", "invoice_id": "I1"}


def upload(api, dataset, content, expected=201):
    response = api.post(f"{API}/imports", data={"dataset": dataset},
                        files={"file": (f"{dataset}.csv", content, "text/csv")})
    assert response.status_code == expected
    return response.json()


def history(api):
    response = api.get(FEED)
    assert response.status_code == 200
    return response.json()["items"]


def test_import_outcomes_noop_and_failed_requests(tmp_path):
    with TestClient(create_app(tmp_path / "history.sqlite3")) as api:
        upload(api, "invoices", INVOICES)
        upload(api, "invoices", INVOICES)
        upload(api, "invoices", INVOICES + "I2,Nova,invalid,2020-01-10,5", 422)
        rejected, repeated, first = history(api)
        assert rejected["import"]["outcome"] == "rejected"
        assert rejected["import"]["counts"] == dict(
            imported=0, total=2, valid=0, invalid=1, duplicate=1, conflict=0
        )
        assert repeated["import"]["counts"]["duplicate"] == 1
        assert repeated["import"]["counts"]["imported"] == 0
        assert first["import"]["counts"]["imported"] == 1
        assert first["import"]["filename"] == "invoices.csv"
        assert first["import_id"] != repeated["import_id"]

        upload(api, "payments", PAYMENTS)
        body = dict(PAIR, revision="4", note="Check customer")
        for expected in (201, 200):
            assert api.post(f"{API}/rejections", json=body).status_code == expected
        for _ in range(2):
            assert api.post(f"{API}/reconciliations", json={}).is_success
        for revision in ("4", "5"):
            result = api.post(f"{API}/settlements", json=dict(PAIR, mode="suggested", revision=revision))
            assert result.status_code == 409
        events = history(api)
        assert len(events) == 5
        assert events[0]["kind"] == "reject"
        assert events[0]["note"] == "Check customer"
        assert all(events[0][key] == value for key, value in PAIR.items())
        assert "private bank text" not in api.get(FEED).text


def test_reapproval_preserves_original_evidence_across_restart(tmp_path):
    path = tmp_path / "history.sqlite3"
    with TestClient(create_app(path)) as api:
        upload(api, "invoices", INVOICES)
        upload(api, "payments", PAYMENTS)
        body = dict(PAIR, revision="2", mode="suggested")
        for expected in (201, 200):
            assert api.post(f"{API}/settlements", json=body).status_code == expected
        original = history(api)[0]
        assert original["amount_paise"] == "10001"
        assert original["settlement_id"] == "1"
        assert original["evidence"]["score"] == 100
        assert original["actor"] == "local_user"
        assert datetime.fromisoformat(original["occurred_at"]).utcoffset() == timedelta(0)
        for note in ("Review again", "Retry"):
            assert api.post(f"{API}/settlements/1/reversal", json={"note": note}).is_success
        manual = dict(body, transaction_id="P2", mode="manual", revision="4")
        assert api.post(f"{API}/settlements", json=manual).status_code == 201
        before = history(api)

    with TestClient(create_app(path)) as api:
        assert history(api) == before
        latest, reversal, earlier, _, _ = before
        assert earlier == original
        assert latest["settlement_id"] == "2"
        assert latest["evidence"] is None
        assert latest["transaction_id"] == "P2"
        assert reversal["kind"] == "reverse"
        assert reversal["settlement_id"] == "1"
        assert reversal["note"] == "Review again"
        assert reversal["amount_paise"] == original["amount_paise"]
        assert reversal["transaction_id"] == original["transaction_id"]


def test_ordering_legacy_timestamps_and_read_only_history(tmp_path, monkeypatch):
    path = tmp_path / "order.sqlite3"
    with TestClient(create_app(path)) as api:
        for timestamp in ["2026-01-01T00:00:00Z", "2026-01-01T00:00:00.000001Z",
                          "2026-01-01T00:00:00.000000Z"]:
            monkeypatch.setattr("app.ingestion.utc_timestamp", lambda: timestamp)
            upload(api, "invoices", INVOICES)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert api.request(method, FEED).status_code == 405
        with closing(sqlite3.connect(path)) as db:
            for statement in ("DELETE FROM audit_events", "UPDATE audit_events SET actor='edited'"):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(statement)
        assert [item["event_id"] for item in history(api)] == ["2", "3", "1"]
        assert api.get(FEED).json()["revision"] == "3"


def test_skipped_audit_insert_prevents_financial_commit(tmp_path):
    path = tmp_path / "skipped.sqlite3"
    with TestClient(create_app(path)) as api, closing(sqlite3.connect(path)) as db:
        db.execute("""
            CREATE TRIGGER skip_event BEFORE INSERT ON audit_events
            WHEN NEW.new_state = 'accepted' BEGIN SELECT RAISE(IGNORE); END
        """)
        result = upload(api, "invoices", INVOICES, 500)
        assert result["error"]["code"] == "WRITE_FAILED"
        assert db.execute("SELECT COUNT(*) FROM invoices").fetchone() == (0,)
        failed, = history(api)
        assert failed["import"]["outcome"] == "failed"
        assert failed["import"]["counts"]["imported"] == 0
