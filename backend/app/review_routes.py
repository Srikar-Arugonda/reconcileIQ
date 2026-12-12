from typing import Annotated, Literal

from fastapi import APIRouter, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from .review import decide, records, reverse


class PairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(pattern=r"\S")
    invoice_id: str = Field(pattern=r"\S")
    revision: str = Field(pattern=r"^(0|[1-9][0-9]*)$")


class Approval(PairRequest):
    mode: Literal["suggested", "manual"]


class Rejection(PairRequest):
    note: str | None = None


class Reversal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None


def review_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["Review"])

    @router.get("/invoices")
    def invoices():
        return records(engine, "invoices")

    @router.get("/payments")
    def payments():
        return records(engine, "payments")

    @router.get("/settlements")
    def settlements():
        return records(engine, "settlements")

    @router.post("/settlements", status_code=201, responses={200: {"description": "Already approved"}})
    def approve(body: Approval):
        status, result = decide(engine, **body.model_dump())
        return JSONResponse(result, status_code=status)

    @router.post("/rejections", status_code=201, responses={200: {"description": "Already rejected"}})
    def reject(body: Rejection):
        status, result = decide(engine, **body.model_dump())
        return JSONResponse(result, status_code=status)

    @router.post("/settlements/{settlement_id}/reversal")
    def undo(settlement_id: Annotated[int, Path(gt=0, le=2**63 - 1)], body: Reversal):
        return reverse(engine, settlement_id, body.note)

    return router
