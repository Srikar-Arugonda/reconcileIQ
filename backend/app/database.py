from pathlib import Path
from sqlite3 import Connection

from sqlalchemy import Engine, URL, create_engine, event

DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "reconcileiq.sqlite3"


def create_database(path: Path) -> Engine:
    engine = create_engine(URL.create("sqlite", database=str(path)))

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: Connection, _record: object) -> None:
        connection.execute("PRAGMA foreign_keys = ON")

    return engine


def check_database(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA schema_version").scalar_one()
        if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
            raise RuntimeError("SQLite foreign key enforcement is disabled")
