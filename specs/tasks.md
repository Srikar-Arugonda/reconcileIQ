# ReconcileIQ MVP implementation plan

Use the [approved requirements](01-requirements.md) for business decisions. Keep the [modular monolith](02-architecture.md). The [data model](03-data-model.md) and [API contract](04-api-contract.md) are drafts. The first browser milestone is T07. T08–T11 complete the MVP. Dependencies identify prerequisites, not permission to start the next task.

## Resolved review decisions

- F01 and F05 follow FR-01, including required `invoice_date`, optional payment descriptions and atomic rejection under BR-10.
- F04 distinguishes suppressed suggestions from manual approval under BR-11. Repeated actions preserve history without extra decision events.
- F02 and F03 define primary classifications and overlapping findings, including pre-invoice payments and possible duplicates without references.
- F05 and F06 require undo and activity history. The contracts include import outcomes, decision evidence and classification counts.

## Implementation order

Each task lists its acceptance criteria, automated checks and a verification step. Run focused Pytest checks after each backend change. Use temporary file-backed SQLite databases for concurrency and restart tests. Record commands and results at each review checkpoint.

### [x] T00a — Initialize the local project and backend

**Depends on** none. [Architecture](02-architecture.md) · [F01](features/F01-data-ingestion.md) F01-AC07 · [F05](features/F05-dashboard.md) F05-AC01.

- Set up the backend and frontend directories, ignore generated files and document startup. Lock Python dependencies with uv. Provide a FastAPI app factory and a versioned health endpoint.
- **Automate** startup and health response checks with Pytest. **Verify** the local API returns HTTP 200 with the database available.

### [x] T00b — Initialize SQLite connectivity

**Depends on** T00a. [Data model](03-data-model.md) · [F01](features/F01-data-ingestion.md) F01-AC07 · [F04](features/F04-review-and-approval.md) F04-AC03.

- Configure a file-backed SQLAlchemy engine, enable foreign keys on every connection, check SQLite at startup and dispose the engine at shutdown.
- **Automate** reopening a temporary database and rejecting an invalid foreign key after reconnect. **Verify** the application starts twice on the same file. Financial constraints follow in T02.

### [x] T00c — Initialize the frontend and connect the stack

**Depends on** T00b. [F05](features/F05-dashboard.md) F05-AC01, F05-AC06.

- Configure React, strict TypeScript, Tailwind and Vite with an npm lockfile. Proxy API requests to FastAPI. Show connection status and allow retry.
- **Automate** type checking and the production build. **Verify** the proxied health endpoint returns a connected SQLite status. See the [README](../README.md) for commands.

### [ ] T01 — Prepare and validate demo inputs

**Depends on** T00c. [F01](features/F01-data-ingestion.md) F01-AC03, F01-AC05 · [F04](features/F04-review-and-approval.md) F04-AC04, F04-AC05 · [F05](features/F05-dashboard.md) F05-AC02 · [F06](features/F06-audit-trail.md) F06-AC03.

- Verify the F01 schema against FR-01 and the F05 examples. Check that the contract distinguishes retries from stale changes and manual selection from suggested approval.
- Prepare synthetic CSVs in `sample_data/` with invoice dates before payments. **Automate** fixture header, unique-ID and exact total checks. **Verify** five invoices, five payment rows, four distinct payments and one identical duplicate.

### [ ] T02 — Establish local persistence and audit writes

**Depends on** T01. [F01](features/F01-data-ingestion.md) F01-AC07 · [F04](features/F04-review-and-approval.md) F04-AC03, F04-AC08 · [F06](features/F06-audit-trail.md) F06-AC05, F06-AC06.

- Extend the T00b database setup with the six model tables and a shared append-only audit writer using the caller's transaction.
- **Automate** direct constraint checks for positive integer paise, foreign keys on every connection, equal settlement amounts, independent active uniqueness on each side, immutable history and atomic rollback on audit failure.
- **Verify** a fresh database initializes, reopens with history intact and permits reuse only after reversal.

### [ ] T03 — Import and inspect both datasets

**Depends on** T02. [F01](features/F01-data-ingestion.md) F01-AC01, F01-AC02, F01-AC03, F01-AC04, F01-AC05, F01-AC06, F01-AC07 · [F06](features/F06-audit-trail.md) F06-AC01, F06-AC05.

- Implement CSV validation, `POST /imports` and invoice/payment reads. Group IDs within the file and recheck stored values under the writer lock. Commit records, summary and event together. Persist only the outcome and event on validation failure.
- **Automate** BOM, quoting, blank rows, malformed headers, leading zeros, invalid dates, missing optional fields, currency, precision, duplicates and conflicts within/across files. Inject a write failure and verify rollback.
- **Verify** a mixed file returns 422 with row numbers, zero inserts and one rejection event. Correct it, reimport twice and restart. Check stable balances and a separate event per attempt.

### [x] T04 — Generate explainable recommendations and review flags

**Depends on** T03 import persistence and the T02 decision tables. [F02](features/F02-reconciliation-engine.md) F02-AC01, F02-AC02, F02-AC03, F02-AC04, F02-AC05, F02-AC06, F02-AC07, F02-AC08, F02-AC09 · [F03](features/F03-discrepancy-detection.md) F03-AC01, F03-AC02, F03-AC06, F03-AC09.

- Implement pure F02 scoring and a second pass for competing claims. Use fixture decisions before review writes exist. Expose read-only computation through `POST /reconciliations`. Block fallback on explicit-reference issues. Present ranked evidence without settling anything.
- **Automate** token boundaries, multiple IDs, description-only and empty evidence, RapidFuzz normalization, score thresholds 60/90, inclusive 10-point ambiguity, ties, rejection filtering, settled references and input permutations.
- **Verify** repeated demo runs yield one strong, one review, one ambiguous and one unmatched payment. No financial or audit writes occur.

### [x] T05 — Approve a selected pair safely

**Depends on** T04. [F04](features/F04-review-and-approval.md) F04-AC01, F04-AC02, F04-AC03, F04-AC04, F04-AC05, F04-AC08, F04-AC09 · [F06](features/F06-audit-trail.md) F06-AC02, F06-AC03, F06-AC05 · [F01](features/F01-data-ingestion.md) F01-AC08.

- Implement settlement reads and explicit suggested/manual approval. Revalidate revision, mode and eligibility under the write lock. Persist settlement and evidence snapshot atomically. Return readable missing-record, mismatch and conflict errors.
- **Automate** selecting either ambiguous candidate, unsuggested manual approval, stale inputs, duplicate clicks, both directions of concurrent allocation using independent connections, and injected audit failure.
- **Verify** one winning settlement and event survive a race, reimport and rerun. A failed write leaves both records open.

### [ ] T06 — Calculate authoritative totals and invoice states

**Depends on** T05. [F05](features/F05-dashboard.md) F05-AC02, F05-AC03, F05-AC07 · [F03](features/F03-discrepancy-detection.md) F03-AC07, F03-AC08.

- Implement `GET /dashboard` and derived record states from one snapshot. Count each payment once by primary classification. Keep overlapping flags separate. Return paise as strings.
- **Automate** empty data, excess receipts, duplicate flags, due yesterday/today, paid invoices, large amounts and both balance identities. Suggestions leave all monetary totals unchanged.
- **Verify** initial invoiced/received totals are ₹54,700/₹28,700. Approving TXN-001 yields ₹12,500 reconciled, ₹42,200 outstanding, ₹16,200 unallocated and three pending payments.

### [ ] T07 — Deliver the first working browser workflow

**Depends on** T06. [F05](features/F05-dashboard.md) F05-AC01, F05-AC02, F05-AC03, F05-AC04, F05-AC05, F05-AC06, F05-AC07 · [F04](features/F04-review-and-approval.md) F04-AC02.

- Build the React/TypeScript and Tailwind views for imports, overview, pending/reconciled review and invoices. Load demo CSVs through normal uploads. Show each file outcome independently. Display evidence, competing claims and explicit selection/confirmation. Refresh server totals after actions.
- **Automate** a browser smoke test against the local backend for upload → run → inspect → approve → refresh. Cover empty/loading states, validation errors, duplicate clicks and stale conflicts. Document frontend and smoke-test commands.
- **Verify** complete the flow without terminal interaction after startup. Reload demo data and confirm T06 totals, paid invoice link and preserved approval. Never reset existing records.

### [ ] T08 — Complete discrepancy detection and presentation

**Depends on** T07. [F03](features/F03-discrepancy-detection.md) F03-AC02, F03-AC03, F03-AC04, F03-AC05, F03-AC06, F03-AC07, F03-AC08, F03-AC09 · [F05](features/F05-dashboard.md) F05-AC04.

- Complete F03 findings, including FR-03 additions above. Show related IDs, expected/received amounts, shortfall or excess and explanations. Recalculate after changes. Keep duplicate imports in history.
- **Automate** ₹9,000 and ₹11,000 against an explicitly referenced ₹10,000 invoice, weak evidence, pre-invoice payments, identical payer details across IDs, multiple references and a second payment after approval.
- **Verify** each difference is ₹1,000 in the correct direction. The invoice stays fully outstanding for either mismatch. All distinct receipts remain counted.

### [ ] T09 — Reject, reconsider and undo

**Depends on** T08. [F04](features/F04-review-and-approval.md) F04-AC04, F04-AC06, F04-AC07, F04-AC08 · [F02](features/F02-reconciliation-engine.md) F02-AC08 · [F06](features/F06-audit-trail.md) F06-AC03, F06-AC04, F06-AC08 · [F05](features/F05-dashboard.md) F05-AC03.

- Backend rejection and reversal actions are implemented with atomic audit events. Connect the F05 controls and confirmations to these endpoints. Manual approval clears only that pair's rejection. Recompute flags, queue and totals after each action.
- **Automate** rejection across restart, fully rejected classification, competing alternatives, manual override, audit failure rollback, repeated undo and delayed reversal after reapproval.
- **Verify** reject → rerun → manually approve → undo restores eligibility and original balances. The old settlement ID cannot reverse its replacement.

### [ ] T10 — Expose truthful activity and import history

**Depends on** T09. [F06](features/F06-audit-trail.md) F06-AC01, F06-AC02, F06-AC03, F06-AC04, F06-AC05, F06-AC06, F06-AC07, F06-AC08 · [F05](features/F05-dashboard.md) F05-AC08.

- Implement read-only `GET /audit-events` and an activity table with import outcomes, counts, decision details and preserved evidence. Resolve historical IDs independently of current status.
- **Automate** tied timestamps, restart ordering, rejected and duplicate-only imports, optional notes, reversal followed by reapproval, failed writes and repeated requests.
- **Verify** every committed decision appears once. Earlier evidence survives recomputation. Failed approvals and suggestions never appear as completed actions.

### [ ] T11 — Verify the complete local MVP

**Depends on** T10. [F01](features/F01-data-ingestion.md) F01-AC08 · [F02](features/F02-reconciliation-engine.md) F02-AC07 · [F03](features/F03-discrepancy-detection.md) F03-AC08 · [F04](features/F04-review-and-approval.md) F04-AC09 · [F05](features/F05-dashboard.md) F05-AC01, F05-AC05, F05-AC06, F05-AC07, F05-AC08 · [F06](features/F06-audit-trail.md) F06-AC06.

- Extend the existing browser test through rejection, manual approval, restart, reversal and history. Run the complete automated suite against an isolated database. Check both balance identities and one active settlement per side after each mutation.
- **Verify** follow the README from a clean checkout, reproduce the demo and repeat with existing data. Confirm a stale second tab cannot change an allocation. Record test results and unresolved deviations for review.

Defer exports, extra charts, background workers, caches and stored recommendation history. No separate services are needed for this workflow.
