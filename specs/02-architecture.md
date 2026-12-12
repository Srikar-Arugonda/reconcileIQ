
# Technical Architecture

## Architecture Style

ReconcileIQ runs locally as a modular monolith. The React frontend calls one FastAPI backend backed by a single SQLite database. API handlers validate requests and translate responses. Backend services own business decisions and transaction boundaries.

## Technology Stack

- React and TypeScript for the frontend
- Tailwind CSS for styling
- FastAPI and Python for the backend
- SQLite and SQLAlchemy for persistence
- RapidFuzz for customer name similarity
- Pytest for backend testing

## Current project structure

| Path | Responsibility |
| --- | --- |
| [backend/app/main.py](../backend/app/main.py) | FastAPI application factory, startup checks, routes and request errors |
| [backend/app/csv_validation.py](../backend/app/csv_validation.py) | CSV parsing, normalization and row validation without database access |
| [backend/app/ingestion.py](../backend/app/ingestion.py) | Duplicate and conflict detection, batch transactions and import audit events |
| [backend/app/reconciliation/](../backend/app/reconciliation/) | Snapshot loading, reference extraction, scoring, classification and competing-payment detection |
| [backend/app/review_routes.py](../backend/app/review_routes.py) | Request validation and review API routes |
| [backend/app/review.py](../backend/app/review.py) | Read snapshots, eligibility checks, settlement and rejection transactions, and decision events |
| [backend/app/reporting.py](../backend/app/reporting.py) | Financial summaries and classification counts |
| [backend/app/audit.py](../backend/app/audit.py) | Shared event writer, snapshot revision and read-only activity history |
| [backend/app/database.py](../backend/app/database.py) | SQLAlchemy engine, SQLite connection checks and foreign key enforcement |
| [backend/app/schema.py](../backend/app/schema.py) | Startup creation of tables, constraints and immutability triggers |
| [backend/app/reconciliation/discrepancies.py](../backend/app/reconciliation/discrepancies.py) | Cross-payment duplicate evidence and date-based invoice findings |
| [backend/tests/](../backend/tests/) | Unit tests for matching and discrepancies, plus API, persistence and concurrent review tests using isolated SQLite files |
| [frontend/src/App.tsx](../frontend/src/App.tsx) | Navigation, refresh, demo uploads and decision lifecycle |
| [frontend/src/api.ts](../frontend/src/api.ts) | Typed API calls and cross-request revision checks |
| [frontend/src/Overview.tsx](../frontend/src/Overview.tsx) | Financial metrics, payment classifications, invoice list and activity |
| [frontend/src/Imports.tsx](../frontend/src/Imports.tsx) | CSV upload forms, validation feedback and import history |
| [frontend/src/Review.tsx](../frontend/src/Review.tsx) | Filtered payments, match evidence, manual selection and decision confirmations |
| [frontend/tests/](../frontend/tests/) | Playwright tests using a dedicated API process and database per test |
| [sample_data/](../sample_data/) | Synthetic CSVs bundled with the frontend for the demo workflow |
| [frontend/vite.config.ts](../frontend/vite.config.ts) | Local development server and API proxy |
| [specs/features/](features/) | Feature behavior and acceptance criteria for the [implementation plan](tasks.md) |

Python dependencies use `backend/pyproject.toml` and `uv.lock`. Frontend dependencies use `frontend/package.json` and `package-lock.json`. See the [README](../README.md) for setup and verification commands.

## Architecture by functional requirement

The [requirements](01-requirements.md) define the business rules. Each row describes the responsible module and its current implementation status.

| Requirement | Status | Responsibility and data flow |
| --- | --- | --- |
| [FR-01 Data ingestion](features/F01-data-ingestion.md) | Implemented in backend | Validate one CSV, compare normalized records by source ID and commit the batch with its audit event. |
| [FR-02 Transaction matching](features/F02-reconciliation-engine.md) | Implemented in backend | Read a consistent snapshot of invoices, payments, active settlements and rejected pairs. A pure engine ranks exact-amount candidates, explains scores and checks competing claims across payments. Runs are read-only. |
| [FR-03 Discrepancy detection](features/F03-discrepancy-detection.md) | Implemented in backend | Combine F02 matching evidence with cross-payment comparisons and invoice due dates. Return current findings and one primary classification per payment. F05 owns display and dashboard aggregation. |
| [FR-04 Manual review](features/F04-review-and-approval.md) | Implemented in backend | Recheck current eligibility on approval, rejection or reversal. Enforce one active settlement per side and equal amounts in SQLite. Commit each decision with its audit event. |
| [FR-05 Dashboard](features/F05-dashboard.md) | Implemented | Reporting derives totals from accepted records and active settlements. React displays server results, collects uploads and review choices, and refreshes after changes. |
| [FR-06 Audit history](features/F06-audit-trail.md) | Implemented | Imports and review decisions append events atomically. Activity exposes the original decision evidence, identifiers and state transitions. |

## Implemented API routes

Vite forwards `/api` from `127.0.0.1:5173` to FastAPI on `127.0.0.1:8000`. FastAPI exposes interactive documentation at `/docs`. The [API contract](04-api-contract.md) also describes planned endpoints.

| Method and path | Request | Response |
| --- | --- | --- |
| `GET /api/v1/health` | No body | `200` with API and SQLite status, or `503` if the database check fails |
| `POST /api/v1/imports` | Multipart form with one `dataset` (`invoices` or `payments`) and one CSV `file` | `201` with revision, import ID, filename, dataset, outcome and counts, including duplicate-only uploads. Invalid CSVs return `422` with errors and zero inserted rows. |
| `POST /api/v1/reconciliations` | Empty JSON object `{}` | `200` with snapshot revision, business date, results, ranked suggestions and payment and invoice findings. Invalid requests return `422`. Database read failures return `503`. |
| `GET /api/v1/dashboard` | No body | Seven financial and review metrics, currency, classification counts, revision and business date |
| `GET /api/v1/audit-events` | No body | Newest-first committed activity, including import outcomes, decision references and historical evidence |
| `GET /api/v1/invoices` | No body | Invoice details, active settlement IDs, overdue flags and business date |
| `GET /api/v1/payments` | No body | Original payment details and active settlement IDs |
| `GET /api/v1/settlements` | No body | Active and reversed settlements in ID order |
| `POST /api/v1/settlements` | Payment and invoice IDs, revision and `suggested` or `manual` mode | `201` with settlement, or `200` for the same active pair |
| `POST /api/v1/rejections` | Payment and invoice IDs, revision and optional note | `201` for a new rejection, `200` for an existing rejection |
| `POST /api/v1/settlements/{settlement_id}/reversal` | Empty JSON object or optional note | `200` with the reversed settlement, including retries |

Malformed JSON and multipart bodies return `400 MALFORMED_REQUEST`. Unsupported or incomplete import requests can return `415` or `422` before an import begins. Storage and audit failures return `500` or `503`. If the commit outcome is uncertain, the API reports `OUTCOME_UNKNOWN`.

## Persistence and import transaction

Startup initializes `imports`, `invoices`, `payments`, `audit_events`, `settlements` and `rejections` in `backend/reconcileiq.sqlite3`. Composite foreign keys enforce equal amounts and partial unique indexes enforce one active settlement per invoice and payment. See the [data model](03-data-model.md).

1. Parse and validate outside the write transaction. Convert decimal INR to integer paise.
2. Acquire the SQLite writer lock with `BEGIN IMMEDIATE` before comparing IDs with stored records. Skip identical duplicates and flag conflicting IDs.
3. Commit accepted rows, the import summary and one audit event together. A validation rejection commits only the summary and event.
4. After a confirmed rollback, attempt to record a storage failure in a separate transaction. A writer lock timeout follows this same path. Retry only the audit transaction. Return `DATABASE_BUSY` with the failed batch if recorded or `AUDIT_FAILED` if persistence cannot be confirmed.

The upload handler reads at most 10 MiB plus one byte from the multipart file to detect overflow. The [F01 parser](features/F01-data-ingestion.md#inputs) enforces quoting and decoded field limits and resumes at recoverable row boundaries. The parser reports structural errors alongside validation errors for independently readable fields, preserving source IDs and physical starting lines where available. Ambiguous columns are excluded from field checks. Each malformed record counts once and stays out of duplicate detection. An unterminated quoted field makes the total unknown.

## Reconciliation snapshot

The service reads the audit revision, source records, active settlements and rejected pairs in one explicit SQLite read transaction. It releases the connection before scoring. The engine indexes open invoices by integer paise, ranks plausible candidates and checks near-top claims across payments. Ambiguity leaves the suggested invoice ID null. The response reports the business date in `Asia/Kolkata`. Reconciliation runs write no records.

### Discrepancy detection

Each run derives findings from the same snapshot as the recommendations. The engine reuses extracted invoice references and checks all distinct receipts, including allocated payments. A shared reference, a reference to another payment's settled invoice, or equal payment date, integer amount and nonblank payer name produces a potential duplicate flag. Payer comparison trims surrounding whitespace and ignores case. An identical reimport contributes no additional receipt.

Each payment appears once in `results`. The engine derives `classification_reason` from the final status, applicable thresholds and findings. The review panel displays the explanation or the corresponding findings. A duplicate flag downgrades a strong recommendation to `NEEDS_REVIEW` while preserving higher-priority classifications. Shared findings list all related IDs. The engine combines evidence for identical groups and keeps partially overlapping groups separate.

Every invoice without an active settlement receives `OUTSTANDING`. It also receives `OVERDUE` when its due date precedes the snapshot's `as_of` date. Invoice findings have an empty transaction list. A subsequent run observes imports, rejections, approvals and reversals without persisting flags or changing balances.

## Review transaction

Each collection read returns its snapshot revision. Match the invoice and payment details to the reconciliation response at that revision. Financial values come from source rows and active settlements. A reversed settlement remains visible in history and releases both source records.

1. Recompute the selected candidate from the server snapshot before acquiring the writer lock. Approval and rejection use explicit source IDs. Manual approval also permits an unsuggested or previously rejected pair.
2. Acquire `BEGIN IMMEDIATE` and check for an already applied action first. For a new approval or rejection, compare both the submitted revision and the scoring snapshot revision with the latest audit event ID. Return `409` for stale requests or conflicting allocations.
3. Recheck the source records, exact amount and availability. Suggested approval and rejection require a current suggestion. Approval clears only the selected pair's rejection. Undo targets the original settlement ID and never reinstates a superseded rejection.
4. Commit the change and its event together. Audit failure rolls back the change. An approval preserves its mode and available scoring evidence. Rejection and reversal preserve optional notes. A retry of an applied action returns existing state without another event.

Startup extends existing audit tables in one schema transaction. New insert checks preserve historical events and their IDs without modifying prior evidence. Unique indexes prevent repeated approval and reversal events for a settlement.

## Audit trail

The import and review services call `append_event` on their existing SQLite connection. The writer requires a returned event ID before the caller can commit. A missing or failed event rolls back the associated financial mutation. A separately recorded failed import describes the rolled-back attempt. Repeated uploads each receive an event, including duplicate-only batches. Reconciliation runs, failed decisions and retries of applied decisions add no events.

Each event records its UTC timestamp, actor and state transition. Import events reference immutable batch counts. Rejection events identify the payment and invoice directly. Approval and reversal events reference the original settlement ID, which resolves to immutable source IDs and an integer paise amount. Approval stores its mode and the available scoring evidence at decision time. Unsuggested manual approvals carry null evidence. Undo appends a reversal and a later approval receives its own settlement ID.

`GET /api/v1/audit-events` reads the complete history and the highest committed event ID in one snapshot. It orders by UTC instant and then numeric event ID, both descending. Parsing timestamps preserves chronological order across older whole-second and newer fractional-second records. The Activity view shows local times with expandable UTC details, notes and saved scoring reasons. Database triggers prevent updates, deletes and replacement of existing audit records. They check the local actor, UTC timestamp, event-specific fields and the corresponding batch outcome, rejection or settlement transition. Suggested approvals require evidence for the selected pair. When evidence is present, the four named signals must have readable reasons and their contributions must sum to the recorded score. The reconciliation engine owns the scoring formula.

## Dashboard and browser workflow

The dashboard reads one reconciliation snapshot. It sums integer paise in Python across accepted invoices, accepted payments and active allocations. Outstanding equals invoiced minus reconciled. Unreconciled receipts equal received minus reconciled. Counts use one primary classification per payment. The browser formats paise strings with integer arithmetic and Indian digit grouping.

The React workspace loads dashboard, invoices, payments, settlements, reconciliation and activity together. It displays them only when all revisions agree and the business dates match. Read retries are bounded. After a conflict the workspace refreshes before accepting another decision. The browser never automatically resubmits a financial action.

Demo loading submits the two bundled CSVs to the ordinary import endpoint. Each file has its own transaction and outcome. The activity feed resolves immutable import and settlement references, ordering events by descending UTC timestamp and event ID. The Imports view filters that feed to show past batches.

## Design Constraints

- The matching engine must be independently testable.
- API routes should not contain core matching logic.
- Monetary amounts must be stored as integer paise.
- Database constraints must enforce one-to-one settlement.
- Approval and its audit record must be atomic.
- Approved reconciliations must survive repeated engine runs.

## Infrastructure

The MVP should run locally.

No microservices, external queues, caching services or cloud infrastructure are required.
