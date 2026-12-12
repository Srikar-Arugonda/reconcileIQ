from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from .database import DEFAULT_DATABASE, check_database, create_database


def create_app(database_path: Path = DEFAULT_DATABASE) -> FastAPI:
    engine = create_database(database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            check_database(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="ReconcileIQ", lifespan=lifespan)

    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        try:
            check_database(engine)
        except (SQLAlchemyError, RuntimeError) as error:
            raise HTTPException(503, "Database unavailable") from error
        return {"status": "ok", "database": "connected"}

    return app


app = create_app()
