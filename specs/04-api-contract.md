# ReconcileIQ API contract

Draft for the local FastAPI backend. See [requirements](01-requirements.md) and [data model](03-data-model.md). All paths below use `/api/v1`. Calls are synchronous. The React client makes explicit review decisions. The server determines eligibility and monetary values.

## Conventions

- JSON requests and responses use UTF-8 and snake_case. Imports use multipart form data. Reject unknown JSON fields. No authentication in the single-user MVP.
- IDs and revisions are strings. Money fields ending in `_paise` contain base-10 integer strings. CSV inputs alone use decimal rupees. Render totals in INR. Dates use `YYYY-MM-DD`, timestamps UTC with a trailing `Z`. Missing optional values are JSON null.
- GET collections return `{ "revision": "7", "items": [] }`. Return complete collections for the local MVP, ordered by source ID or ascending internal ID, except for newest-first audit history. Empty results are successful. A revision identifies the database snapshot, including audit events. Never combine review data from different revisions.
- POST fields are required unless marked optional. A successful write returns its committed revision. A new reconciliation run is read-only.

## Imports

**POST /imports** accepts multipart fields `dataset` (`invoices` or `payments`) and `file` (one CSV using the [F01 schema](features/F01-data-ingestion.md#inputs), including required `invoice_date` and `due_date` for invoices). Each submitted CSV is one attempt. Malformed HTTP requests without a usable dataset and file fail before import validation.

**201 Created** includes duplicate-only successes. Counts exclude the header and classify each readable record once. Valid means new and eligible for insertion. Conflict is a subset of invalid. Ignore blank rows. Return the source ID on row errors when available.

```json
{
  "revision": "7",
  "import_id": "4",
  "dataset": "payments",
  "filename": "payments.csv",
  "outcome": "accepted",
  "counts": {"total": 3, "valid": 2, "duplicate": 1, "invalid": 0, "conflict": 0, "imported": 2}
}
```

**422 Unprocessable Content** reports all detectable errors together. A rejected attempt commits its audit event and zero financial rows. Use one-based physical starting lines including the header. File-level errors may have null row or field. Unknown counts are null. Imported is always zero on rejection.

```json
{
  "revision": "8",
  "import_id": "5",
  "dataset": "payments",
  "filename": "payments.csv",
  "outcome": "rejected",
  "counts": {"total": 3, "valid": 1, "duplicate": 0, "invalid": 2, "conflict": 1, "imported": 0},
  "error": {
    "code": "IMPORT_INVALID",
    "message": "Correct the CSV and resubmit the entire file.",
    "details": [
      {"row": 3, "identifier": "T03", "field": "amount", "code": "INVALID_AMOUNT", "message": "Use at most two decimal places."},
      {"row": 4, "identifier": "T02", "field": "transaction_id", "code": "ID_CONFLICT", "message": "T02 differs from the stored payment."}
    ]
  }
}
```

File and field limits from [F01](features/F01-data-ingestion.md#inputs) produce `FILE_TOO_LARGE` and `FIELD_TOO_LONG` in the 422 error details. Other validation codes include `INVALID_CSV`, `MISSING_HEADER`, `REQUIRED_FIELD`, `INVALID_DATE` and `UNSUPPORTED_CURRENCY`. Reuploading creates another audited attempt. Identical financial records are skipped.

## Records and manual selection

**GET /invoices**, **GET /payments** and **GET /settlements** return collections. Example items in that order follow. The first two show open records before approval. The third shows the resulting active settlement.

```json
[
  {"invoice_id":"001","customer_name":"Asha","invoice_date":"2026-05-01","due_date":"2026-05-31","amount_paise":"125000","import_id":"1","active_settlement_id":null,"overdue":false},
  {"transaction_id":"T01","transaction_date":"2026-05-10","payer_name":"Asha","description":"Invoice 001","amount_paise":"125000","import_id":"4","active_settlement_id":null},
  {"settlement_id":"20","invoice_id":"001","transaction_id":"T01","amount_paise":"125000","approved_at":"2026-05-11T09:00:00Z","reversed_at":null}
]
```

Invoice collections also include `as_of` at the top level for overdue evaluation. For manual selection, show all open invoices matching the unallocated payment's amount, including previously rejected pairs. Settlement history includes reversed rows.

## Run reconciliation

**POST /reconciliations** with `{}` computes a fresh snapshot. **200 OK** returns explainable suggestions and separate findings. No settlement, rejection or audit revision changes. Example values illustrate the response shape. Scoring policy remains in the matching feature specification.

```json
{
  "revision":"8",
  "as_of":"2026-05-11",
  "results":[{"transaction_id":"T01","classification":"STRONG_MATCH","classification_reason":"Exact reference and amount, score of at least 90, and no review flags.","suggested_invoice_id":"001","settlement_id":null,"reason_codes":[]}],
  "suggestions":[{
    "transaction_id":"T01","invoice_id":"001","score":90,"name_similarity":100,"days_from_due":-21,
    "signals":[
      {"name":"amount","points":40,"reason":"Exact amount"},
      {"name":"reference","points":30,"reason":"Invoice 001 appears in the description"},
      {"name":"customer_name","points":20,"reason":"Exact payer name"},
      {"name":"date","points":0,"reason":"21 days before the due date"}
    ]
  }],
  "findings":[
    {"code":"OUTSTANDING","invoice_ids":["001"],"transaction_ids":[],"reason":"Invoice has no active settlement."}
  ]
}
```

Return one result per payment using [F02 classification precedence](features/F02-reconciliation-engine.md). Use null for no single recommendation. Reconciled payments include the active settlement ID. Return plausible suggestions ordered by transaction ID, descending score and invoice ID. Expose actual signal contributions, similarity and signed days from due date. Explain missing evidence. Each result includes a readable `classification_reason` based on the final classification. Ranking never settles a payment.

Use [F03 codes](features/F03-discrepancy-detection.md#outputs) for findings and payment reason codes. Include all relevant invoice and transaction IDs and a readable reason. Multiple flags may overlap. For `UNDERPAYMENT` and `OVERPAYMENT` include `expected_paise`, `received_paise` and absolute `difference_paise`. Fully suppressed candidates yield `REJECTED`. Ambiguous results return a null `suggested_invoice_id`.

`POTENTIAL_DUPLICATE_PAYMENT` lists related transaction IDs. A group linked only by payer, date and amount has an empty `invoice_ids` array. Invoice-only findings have empty `transaction_ids`. Overdue invoices receive both `OUTSTANDING` and `OVERDUE`. Use `results` for payment counts because findings may overlap.

## Review actions

Each row below is an independent example. Responses include `revision`. Each state change commits one event. Rejection and reversal accept an optional string `note`.

| Method and path | JSON request | Success body |
| --- | --- | --- |
| POST /settlements | `{"transaction_id":"T01","invoice_id":"001","mode":"suggested","revision":"8"}` | 201, `revision` and `settlement` containing the full settlement item above |
| POST /rejections | `{"transaction_id":"T01","invoice_id":"001","revision":"8"}` | 201, `{"revision":"9","transaction_id":"T01","invoice_id":"001","state":"rejected"}` |
| POST /settlements/{settlement_id}/reversal | `{}` | 200, `revision` and `settlement` with the original ID and populated `reversed_at` |

- Approval requires explicit selection even for a single suggestion. Mode `suggested` and rejection require a current suggestion. Mode `manual` permits an eligible pair without a suggestion and supersedes any rejection of that pair.
- Recheck the revision and current eligibility before committing. A rejected pair stays suppressed across restarts and reruns. Reversing an approval restores eligibility, including for a previously rejected pair.
- After a timeout, fetch current records and audit history before resubmitting. Return 200 with the existing result and current revision for the same active approval, existing rejection or already reversed settlement ID. These retries append no events and never reverse a replacement. Check revision before any new approval or rejection.

## Dashboard and audit

**GET /dashboard** returns **200 OK** using FR-05. Empty datasets yield zero values. Unreconciled received equals received minus reconciled. Count open invoices due before `as_of`. Count every payment once by F02 primary classification, reporting zero for empty categories.

```json
{"revision":"9","currency":"INR","total_invoiced_paise":"200000","total_received_paise":"150000","total_reconciled_paise":"125000","outstanding_paise":"75000","transactions_requiring_review":1,"as_of":"2026-05-11","unreconciled_received_paise":"25000","overdue_invoices":0,"classification_counts":{"RECONCILED":1,"STRONG_MATCH":0,"NEEDS_REVIEW":0,"AMBIGUOUS":0,"REJECTED":0,"UNMATCHED":1}}
```

**GET /audit-events** returns **200 OK** with the collection envelope ordered by descending timestamp then descending event ID. Each item includes participating source IDs when applicable, resolved through the settlement for approval and reversal. Import events include an `import` object with dataset, filename, outcome and counts as above. Include approval and reversal amounts, rejection/reversal notes and original approval evidence when available. Use null for inapplicable fields.

```json
{"event_id":"9","occurred_at":"2026-05-11T09:00:00Z","kind":"approve","actor":"local_user","amount_paise":"125000","mode":"manual","note":null,"evidence":null,"import_id":null,"invoice_id":"001","transaction_id":"T01","settlement_id":"20","previous_state":"eligible","new_state":"active","import":null}
```

## Error handling

Return a stable code, human-readable message and details array. Include the current revision when known. Never expose database exceptions or stack traces.

```json
{"revision":"9","error":{"code":"STALE_REVIEW","message":"Refresh the records and review the pair again.","details":[]}}
```

| HTTP | Codes and recovery |
| --- | --- |
| 400 / 415 | `MALFORMED_REQUEST` / `UNSUPPORTED_MEDIA_TYPE`. Correct the request encoding. |
| 404 | `RECORD_NOT_FOUND` for an unknown invoice, payment or settlement. |
| 409 | `STALE_REVIEW`, `ALREADY_SETTLED`, `NOT_SUGGESTED`. Refresh before another decision. |
| 422 | `INVALID_REQUEST` for schema errors, `AMOUNT_MISMATCH` for unequal manual selections, or `IMPORT_INVALID` as above. |
| 503 | `DATABASE_BUSY` or `STORAGE_UNAVAILABLE`. Check persisted state before retrying. |
| 500 | `WRITE_FAILED` or `AUDIT_FAILED`. Roll back the action if uncommitted. Report an unavailable audit trail explicitly. |

For a failed import with a separately committed failure event, include its import ID, revision, outcome `failed` and counts with zero imported. If commit status is uncertain, return `503` with `OUTCOME_UNKNOWN` and omit unverified counts. Refresh records and audit history before retrying.
