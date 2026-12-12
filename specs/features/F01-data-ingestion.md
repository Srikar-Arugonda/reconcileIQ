# F01 — Data Ingestion

**Requirement:** FR-01 | **Priority:** P0

## Objective

Allow a business owner to import invoice records and incoming bank payments without manually entering each record. Importing the same data again must not change financial totals.

## User story

As a business owner, I want to upload two CSV files and see which records were imported, skipped or rejected so that I can trust the data used for reconciliation.

## Inputs

Two separate UTF-8 CSV uploads (UTF-8 BOM accepted). Use the [FR-01 schema](../01-requirements.md#fr-01-data-ingestion). Column order is flexible. Each CSV is limited to 10 MiB including any BOM. Each decoded field, including header and ignored fields, is limited to 1,048,576 characters before trimming. Return `FILE_TOO_LARGE` or `FIELD_TOO_LONG` and reject the batch on overflow.

Use commas as delimiters. Double quotes must enclose the entire field. Double any embedded quote. Allow commas and line breaks inside quoted fields. Reject stray quotes and text after a closing quote. Continue validation at the next recoverable record boundary. An unterminated quoted field consumes the remaining lines, so the record count is unknown.

| Dataset | Required columns | Optional columns |
| --- | --- | --- |
| Invoices | `invoice_id`, `customer_name`, `invoice_date`, `due_date`, `amount` | `currency` |
| Payments | `transaction_id`, `transaction_date`, `amount` | `payer_name`, `description`, `currency` |

**Invoices**

```csv
invoice_id,customer_name,invoice_date,due_date,amount
INV-001,Acme Technologies,2026-12-01,2026-12-05,12500.00
INV-002,GreenLeaf Solutions,2026-12-01,2026-12-07,8200.00
```

**Bank transactions**

```csv
transaction_id,description,amount,transaction_date
TXN-001,ACME TECHNOLOGIES INV-001,12500.00,2026-12-05
TXN-002,GREENLEAF SOLUTIONS,8200.00,2026-12-09
```

All amounts are positive incoming amounts in INR. Dates use `YYYY-MM-DD`. Identifiers are stable external IDs in their respective datasets. This MVP represents one business and one bank account.

## Expected behavior

1. Validate the file structure and required headers before importing any records. Reject missing required headers and repeated recognized headers. Ignore unknown columns. Default omitted currency to INR and reject other currencies. Treat column order as irrelevant.
2. Read records using a CSV parser that supports quoted values. Ignore entirely blank rows.
3. Trim surrounding whitespace from fields. Require non-empty values for required fields. Map empty optional payer names and descriptions to null. Preserve the cleaned original customer name and transaction description for display.
4. Validate actual calendar dates and require `invoice_date <= due_date`. Parse amounts using decimal arithmetic; reject non-finite values, zero, negative amounts, currency symbols, grouping separators and precision beyond two decimal places. Store amounts as integer paise, never floats.
5. For each valid record, compare its ID and normalized fields with existing records, including earlier rows from the current import:
   - New ID qualifies for insertion after batch validation.
   - Same ID and identical normalized fields: skip as an identical duplicate.
   - Same ID but different fields: report a conflict; do not overwrite the existing record.
6. Validate every readable row. Any file error, invalid row or conflicting ID rejects the entire CSV (BR-10). Mark every member of a conflicting ID group invalid. For identical new rows, count the first as valid and the rest as duplicates.
7. Commit the import summary, audit event and all new records atomically. On validation rejection, commit only the summary and event. On storage failure roll back the batch and follow the failure handling in the data model.
8. Return the outcome. Imported records become available for matching without approving any matches.

## Outputs

Return dataset, filename, import ID, outcome and counts. Total equals valid new plus duplicate plus invalid rows. Conflict count is a subset of invalid rows. Imported equals valid on acceptance and zero on rejection. Return all detectable errors with row, identifier and reason where available. Use file-level errors and null unknown counts for unreadable files.

## Business rules

- IDs are unique within each dataset; enforce uniqueness at the database level (BR-07).
- ID comparison is case-sensitive after trimming. Use exact ID matching for duplicate detection; equal amounts and dates alone do not establish identity.
- Repeat imports must not change existing financial records or approved reconciliations.
- No silent overwrites or deletion of financial records.
- Persist import history and the associated audit event in the same transaction as successful batch changes (see F06).

## Edge cases

- Empty or header-only file; missing required columns; malformed quoting.
- Quoted descriptions containing commas; leading/trailing whitespace; blank rows.
- Invalid calendar date, blank ID, missing invoice date, reversed dates, optional empty description, invalid amount or more than two decimal places.
- Identical duplicates within a file or across imports.
- A conflicting ID within a file or across imports.
- Distinct transaction IDs with the same amount and description (retain both; F03 handles possible duplicate payments).

## Acceptance criteria

- **F01-AC01:** A valid invoice or transaction CSV imports every valid record, with amounts stored exactly in paise (e.g. `12500.99` becomes `1250099`). Payments without description or payer name are valid.
- **F01-AC02:** Re-importing the same file inserts zero records, reports identical duplicates and leaves monetary totals unchanged.
- **F01-AC03:** A mixed file inserts zero records, reports all readable errors with row numbers and reasons, and records one rejected attempt.
- **F01-AC04:** Reusing an existing ID with a different amount reports a conflict and preserves the original record.
- **F01-AC05:** A missing required header (including `invoice_date`), a due date before the invoice date, a non-INR currency or structurally malformed CSV inserts no records and produces a readable error.
- **F01-AC06:** Distinct IDs with identical amounts and descriptions remain separate records.
- **F01-AC07:** Accepted records and import history remain available after an application restart.
- **F01-AC08:** A repeat import does not remove or change any previously approved reconciliation.

## Dependencies

Backend foundation, database schema and a minimal import audit event mechanism. The import UI is covered by F05.

## Out of scope

Bank APIs, automatic header mapping, Excel/PDF ingestion, outgoing transactions, currency conversion, correction or deletion of previously imported records.
