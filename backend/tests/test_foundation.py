import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.database import create_database
from app.main import create_app


def test_health_after_restart(tmp_path):
    path = tmp_path / "test.sqlite3"
    for _ in range(2):
        with TestClient(create_app(path)) as client:
            assert path.exists()
            response = client.get("/api/v1/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok", "database": "connected"}


def test_foreign_keys_on_new_connections(tmp_path):
    engine = create_database(tmp_path / "test.sqlite3")
    with engine.begin() as db:
        db.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        db.exec_driver_sql("CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))")
        db.exec_driver_sql("INSERT INTO parent VALUES (1)")
    engine.dispose()

    with engine.begin() as db:
        assert db.exec_driver_sql("SELECT id FROM parent").scalar_one() == 1
        with pytest.raises(IntegrityError):
            db.exec_driver_sql("INSERT INTO child VALUES (2)")
    engine.dispose()
