from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    customer_name: str
    invoice_date: date
    due_date: date
    amount_paise: int


@dataclass(frozen=True)
class Payment:
    transaction_id: str
    transaction_date: date
    amount_paise: int
    payer_name: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Settlement:
    settlement_id: str
    transaction_id: str
    invoice_id: str
