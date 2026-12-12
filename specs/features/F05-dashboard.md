# F05 — Dashboard and User Interface

**Requirement:** FR-05 | **Priority:** P0 for the complete import-to-approval flow; P2 for export and additional visualizations.

## Objective

Provide a simple, professional interface that makes financial reconciliation understandable to a small business owner. Users should be able to complete the core workflow without a terminal or knowledge of the matching algorithm.

## User story

As a business owner, I want to see how much money I expected, received and reconciled, and resolve outstanding issues from one place.

## Inputs

Import results, stored invoices and bank transactions, current recommendations, active reconciliations, rejection and discrepancy states, audit events and backend summary metrics.

## Expected behavior

### 1. Overview

Display the following metrics calculated from persisted records by the backend. All amounts are INR and formatted for display from integer paise.

| Metric | Definition |
| --- | --- |
| Total invoiced | Sum of amounts of all stored invoices |
| Total received | Sum of amounts of all unique stored incoming transactions |
| Reconciled amount | Sum of transaction amounts in active reconciliations |
| Outstanding invoice amount | Sum of invoices without an active reconciliation |
| Unreconciled received amount | Total received minus reconciled amount |
| Pending transactions | Count of transactions without active reconciliation, including unmatched/rejected ones |
| Overdue invoices | Count of outstanding invoices due before the current `as_of` date |

Suggested matches must not be included in the reconciled amount. Outstanding invoice amount must not be computed as total invoiced minus total received: some payments may be unidentified. Under the one-to-one exact-amount model, total invoiced equals reconciled plus outstanding; total received equals reconciled plus unreconciled received.

Display transaction counts using F02 primary classifications. Every transaction belongs to exactly one primary category; additional discrepancy reasons may overlap without increasing the total count.

### 2. Imports

Provide separate CSV upload controls for invoices and bank transactions. Show the F01 schema with `invoice_date` marked required. Display file-level errors and import summaries with duplicate, invalid and conflicting row counts. Provide access to past import batches. Include a button to run reconciliation after data is imported.

### 3. Review queue

Show transactions in a filterable list with their amount, date, description, status and suggested invoice. Filters should at least distinguish pending and reconciled transactions; optionally filter by classification.

A details panel should show ranked candidates, score breakdown, reasons, amount discrepancies and competing invoices or payments. Enable the review actions defined in F04: approval with an explicit selected candidate, rejection, explicit manual selection (including previously rejected pairs), and undo. Show an appropriate confirmation before changing a decision and a clear error for conflicts. Refresh affected records and totals after mutations. A score is a heuristic, not a confidence percentage.

### 4. Invoices

List invoice ID, customer, amount, invoice date, due date and derived status (`PAID`, `OUTSTANDING`, `OVERDUE`). For paid invoices, show the associated transaction ID. An outstanding invoice may have a suggestion but remains outstanding until approval.

### 5. Activity history

Expose import and decision activity from F06 as a simple chronological list or table. This may be a standalone view or a section in an existing page; a separate page is not required.

### 6. Demo dataset

Include a small checked-in synthetic invoice CSV and bank transaction CSV. A `Load Demo Data` action should import them using F01's normal validation and deduplication path. Repeated clicks must not duplicate records or erase existing decisions. Do not reset real user data to load demo data. Advise using an empty local database for the reproducible interview demo.

Example demo records:

```csv
invoice_id,customer_name,invoice_date,due_date,amount
INV-001,Acme Technologies,2026-12-01,2026-12-05,12500.00
INV-002,GreenLeaf Solutions,2026-12-01,2026-12-07,8200.00
INV-003,Nova Systems,2026-12-01,2026-12-08,5000.00
INV-004,Nova Systems,2026-12-01,2026-12-09,5000.00
INV-005,BlueSky Digital,2026-12-01,2026-12-10,24000.00
```

```csv
transaction_id,description,amount,transaction_date
TXN-001,ACME TECHNOLOGIES INV-001,12500.00,2026-12-05
TXN-002,GREENLEAF SOLUTIONS,8200.00,2026-12-09
TXN-003,NOVA SYSTEMS,5000.00,2026-12-09
TXN-004,RAHUL TRANSFER,3000.00,2026-12-10
TXN-001,ACME TECHNOLOGIES INV-001,12500.00,2026-12-05
```

The demo must produce one strong match, one reference-free recommendation for review, one ambiguous transaction, one unmatched transaction and one skipped duplicate row. Initial totals are INR 54,700 invoiced, INR 28,700 received, INR 0 reconciled and INR 54,700 outstanding. Approving TXN-001 changes the reconciled amount to INR 12,500, outstanding to INR 42,200 and unreconciled received to INR 16,200.

## UI guidelines

- Use a simple navigation layout for Overview, Imports, Review and Invoices. Place Activity wherever it fits best.
- Use clear status labels, readable tables, consistent amount formatting and visible loading, empty, success and error states.
- Keep frontend logic focused on presentation. All financial decisions, totals and eligibility checks come from the backend.
- Disable repeated submissions while pending, but still rely on backend idempotency and constraints.
- Prefer a complete working workflow over extra charts, animation or decorative elements. A basic breakdown chart is optional.

## Acceptance criteria

- **F05-AC01:** From an empty database, a user can import both files, run reconciliation, review candidates and approve a payment without using a terminal.
- **F05-AC02:** The demo dataset produces the specified counts and initial totals.
- **F05-AC03:** Approving TXN-001 produces the specified updated totals and paid status; undo restores the initial balances and open invoice status.
- **F05-AC04:** Ambiguous and discrepancy cases display evidence and do not appear as confirmed settlements.
- **F05-AC05:** Repeated demo loads or repeated imports do not duplicate financial totals or erase decisions.
- **F05-AC06:** Empty datasets, validation errors, loading states and stale approval conflicts are handled without a broken screen.
- **F05-AC07:** Invoice states, review queue and dashboard remain consistent after refresh or restart.
- **F05-AC08:** Activity history is visible for all import outcomes and committed decisions.

## Dependencies

Backend API contract, F01–F04 and F06 activity endpoint. Frontend shell may be built independently; integrate against real API responses for final acceptance.

## Out of scope

Authentication, user management, real bank connections, multi-currency views, production mobile design, elaborate charting and an AI chatbot. CSV report export is a stretch goal only; do not prioritize it over the core workflow.
