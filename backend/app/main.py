from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import SQLAlchemyError

from .csv_validation import Dataset
from .database import DEFAULT_DATABASE, check_database, create_database
from .ingestion import ImportFailure, import_csv
from .reconciliation.service import run_reconciliation
from .schema import initialize_schema


class ReconciliationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def request_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "details": []}},
        status_code=status,
    )


def create_app(database_path: Path = DEFAULT_DATABASE) -> FastAPI:
    engine = create_database(database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            check_database(engine)
            initialize_schema(engine)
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

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        if request.url.path == "/api/v1/reconciliations":
            return request_error(422, "INVALID_REQUEST", "Send an empty JSON object.")
        if request.url.path != "/api/v1/imports":
            return await request_validation_exception_handler(request, error)
        if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
            return request_error(415, "UNSUPPORTED_MEDIA_TYPE", "Use multipart/form-data.")
        return request_error(422, "INVALID_REQUEST", "Provide a CSV file and dataset invoices or payments.")

    @app.post("/api/v1/imports", status_code=201)
    async def upload(request: Request, file: UploadFile, dataset: Dataset = Form()) -> JSONResponse:
        form = await request.form()
        if len(form.multi_items()) != 2:
            return request_error(422, "INVALID_REQUEST", "Send exactly one dataset and one file.")
        try:
            summary = await run_in_threadpool(
                import_csv, engine, dataset, file.filename or "", await file.read()
            )
        except ImportFailure as error:
            status = 503 if error.code in {"DATABASE_BUSY", "OUTCOME_UNKNOWN"} else 500
            return JSONResponse({
                **error.summary,
                "error": {"code": error.code, "message": str(error), "details": []},
            }, status_code=status)
        return JSONResponse(summary, status_code=422 if "error" in summary else 201)

    @app.post("/api/v1/reconciliations")
    def reconcile_payments(body: ReconciliationRequest):
        try:
            return run_reconciliation(engine)
        except SQLAlchemyError:
            return request_error(503, "STORAGE_UNAVAILABLE", "Cannot read reconciliation data.")

    return app


app = create_app()
