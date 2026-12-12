"""Validate and normalize F01 uploads without accessing the database."""

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Literal

Dataset = Literal["invoices", "payments"]
REQUIRED = {
    "invoices": ("invoice_id", "customer_name", "invoice_date", "due_date", "amount"),
    "payments": ("transaction_id", "transaction_date", "amount"),
}
OPTIONAL = {"invoices": ("currency",), "payments": ("payer_name", "description", "currency")}
MAX_AMOUNT = Decimal("92233720368547758.07")


@dataclass
class Batch:
    dataset: Dataset
    total: int | None = 0
    groups: dict[str, list[tuple[int, dict]]] = field(default_factory=dict)
    errors: list[dict] = field(default_factory=list)

    @property
    def key(self) -> str:
        return REQUIRED[self.dataset][0]

    def error(self, code, message, row=None, field=None, identifier=None):
        self.errors.append(dict(code=code, message=message, row=row,
                                field=field, identifier=identifier))


def parse_amount(value: str) -> int | None:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        return None
    amount = Decimal(value)
    if amount <= 0 or amount > MAX_AMOUNT:
        return None
    return int(amount * 100)


def valid_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_row(batch: Batch, line: int, fields: dict[str, str]) -> None:
    identifier = fields.get(batch.key) or None
    required = REQUIRED[batch.dataset]
    record = {name: fields.get(name) or None for name in required + OPTIONAL[batch.dataset]}
    error_count = len(batch.errors)

    def report(name, code, message):
        batch.error(code, message, line, name, identifier)

    for name in required:
        if not record[name]:
            report(name, "REQUIRED_FIELD", f"{name} is required.")
        elif name.endswith("_date") and not valid_date(record[name]):
            report(name, "INVALID_DATE", "Use a valid YYYY-MM-DD calendar date.")

    if batch.dataset == "invoices":
        issued, due = record["invoice_date"], record["due_date"]
        if issued and due and valid_date(issued) and valid_date(due) and due < issued:
            report("due_date", "INVALID_DATE", "Due date precedes invoice date.")

    if record.pop("currency") not in (None, "INR"):
        report("currency", "UNSUPPORTED_CURRENCY", "Only INR is supported.")
    amount = record.pop("amount")
    if amount:
        record["amount_paise"] = parse_amount(amount)
        if record["amount_paise"] is None:
            report("amount", "INVALID_AMOUNT",
                   "Use positive INR up to 92233720368547758.07 with at most two decimal places.")

    if len(batch.errors) == error_count:
        batch.groups.setdefault(identifier, []).append((line, record))


def parse_csv(dataset: Dataset, content: bytes) -> Batch:
    batch = Batch(dataset)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        batch.total = None
        batch.error("INVALID_CSV", "The file must be UTF-8.")
        return batch

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    headers = None
    try:
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            values = [value.strip() for value in values]
            if not any(values):
                continue
            if headers is None:
                headers = values
                for name in REQUIRED[dataset] + OPTIONAL[dataset]:
                    if name in REQUIRED[dataset] and name not in headers:
                        batch.error("MISSING_HEADER", f"Missing {name}.", line, name)
                    if headers.count(name) > 1:
                        batch.error("INVALID_CSV", f"Repeated {name}.", line, name)
                if batch.errors:
                    batch.total = None
                    return batch
                continue

            batch.total += 1
            fields = dict(zip(headers, values))
            if len(values) != len(headers) or any("\x00" in value for value in values):
                batch.error("INVALID_CSV", "Invalid column count or null character.",
                            line, identifier=fields.get(batch.key) or None)
                continue
            validate_row(batch, line, fields)
    except csv.Error as error:
        batch.total = None
        batch.error("INVALID_CSV", f"Malformed CSV: {error}.", line)

    if batch.total == 0:
        batch.error("INVALID_CSV", "Provide headers and at least one data row.")
    return batch
