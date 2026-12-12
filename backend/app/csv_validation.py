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
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_FIELD_CHARS = 1_048_576
# Let the parser finish even oversized fields so later rows remain readable.
csv.field_size_limit(max(csv.field_size_limit(), MAX_UPLOAD_BYTES))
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


def validate_row(batch: Batch, line: int, fields: dict[str, str], unreadable: set[str],
                 errors_before_row: int) -> None:
    identifier = fields.get(batch.key) or None
    required = REQUIRED[batch.dataset]
    record = {name: fields.get(name) or None for name in required + OPTIONAL[batch.dataset]}

    def report(name, code, message):
        batch.error(code, message, line, name, identifier)

    for name in required:
        if name in unreadable:
            continue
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

    if batch.total is not None and len(batch.errors) == errors_before_row:
        batch.groups.setdefault(identifier, []).append((line, record))


# Consume escaped pairs until the single closing quote. The reader below
# decodes multiline values but tolerates malformed quoting for diagnostics.
QUOTED_FIELD = re.compile(r'"[^"]*+(?:""[^"]*+)*+"')


def field_errors(text: str, offset: int, values: list[str]) -> tuple[list[tuple[int, str, str]], bool]:
    """Validate raw quoting and decoded sizes without discarding other fields."""
    problems = []
    for index, value in enumerate(values):
        if len(value) > MAX_FIELD_CHARS:
            problems.append((index, "FIELD_TOO_LONG", f"CSV fields may contain at most {MAX_FIELD_CHARS:,} characters."))
        if "\x00" in value:
            problems.append((index, "INVALID_CSV", "Null character in CSV field."))
        if text.startswith('"', offset):
            quoted = QUOTED_FIELD.match(text, offset)
            if not quoted:
                problems.append((index, "INVALID_CSV", "Unterminated quoted field."))
                return problems, True
            offset = quoted.end()
            if offset < len(text) and text[offset] not in ",\r\n":
                problems.append((index, "INVALID_CSV", "Unexpected text after closing quote."))
                if index + 1 < len(values):
                    offset = text.index(",", offset)
        else:
            if '"' in value:
                problems.append((index, "INVALID_CSV", "A double quote inside an unquoted field is invalid."))
            offset += len(value)
        offset += 1  # delimiter
    return problems, False


def parse_csv(dataset: Dataset, content: bytes) -> Batch:
    batch = Batch(dataset)
    if len(content) > MAX_UPLOAD_BYTES:
        batch.total = None
        batch.error("FILE_TOO_LARGE", "CSV files may contain at most 10 MiB.")
        return batch
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        batch.total = None
        batch.error("INVALID_CSV", "The file must be UTF-8.")
        return batch

    stream = StringIO(text, newline="")
    reader = csv.reader(stream, strict=False)
    headers = None
    unavailable = set()
    while True:
        line = reader.line_num + 1
        offset = stream.tell()
        values = next(reader, None)
        if values is None:
            break
        problems, unterminated = field_errors(text, offset, values)
        if unterminated:
            batch.total = None
        values = [value.strip() for value in values]
        if not problems and not any(values):
            continue
        if headers is None:
            for index, code, message in problems:
                batch.error(code, message, line)
                values[index] = ""
            headers = values
            for name in REQUIRED[dataset] + OPTIONAL[dataset]:
                if name in REQUIRED[dataset] and name not in headers:
                    batch.error("MISSING_HEADER", f"Missing {name}.", line, name)
                    unavailable.add(name)
                if headers.count(name) > 1:
                    batch.error("INVALID_CSV", f"Repeated {name}.", line, name)
                    unavailable.add(name)
            if batch.errors:
                batch.total = None
            continue

        errors_before_row = len(batch.errors)
        unreadable = unavailable.copy()
        for index, _, _ in problems:
            if index < len(headers):
                unreadable.add(headers[index])
        fields = {name: value for name, value in zip(headers, values) if name not in unreadable}
        identifier = fields.get(batch.key) or None
        for index, code, message in problems:
            name = headers[index] if index < len(headers) else None
            batch.error(code, message, line, name, identifier)
        if unterminated:
            unreadable.update(headers[len(values):])
        elif len(values) != len(headers):
            batch.error("INVALID_CSV", "Invalid column count.", line, identifier=identifier)
        if batch.total is not None:
            batch.total += 1
        validate_row(batch, line, fields, unreadable, errors_before_row)

    if batch.total == 0:
        batch.error("INVALID_CSV", "Provide headers and at least one data row.")
    return batch
