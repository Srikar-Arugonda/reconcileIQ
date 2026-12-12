# ReconcileIQ

Local invoice and bank payment reconciliation. The local API imports invoice and incoming payment CSVs into SQLite and generates explainable match recommendations. The [implementation plan](specs/tasks.md) tracks the financial features.

## Setup

Use Python 3.12+, uv, Node.js 22.12+ and npm. From the repository root install the locked dependencies.

```sh
uv sync --directory backend --locked
npm ci --prefix frontend
```

## Run locally

Start the backend in one terminal.

```sh
uv run --directory backend uvicorn app.main:app --reload
```

Start the frontend in a second terminal.

```sh
npm run dev --prefix frontend
```

Open [ReconcileIQ](http://127.0.0.1:5173). Vite forwards requests to the local API on port 8000. [FastAPI docs](http://127.0.0.1:8000/docs) list available routes.

## Dashboard walkthrough

1. Open **Imports** to upload separate invoice and payment CSVs, or choose **Load Demo Data**. Use an empty local database for the expected demo totals. Demo uploads add records to the current workspace and follow normal duplicate checks.
2. Choose **Run reconciliation**. In **Review**, inspect the ranked evidence, select an invoice and confirm approval. You can also reject a suggestion, manually select an eligible invoice or undo a decision under **Reconciled**.
3. Check **Overview**, **Invoices** and **Activity**. The demo starts at ₹54,700 invoiced and ₹28,700 received. Approving TXN-001 reconciles ₹12,500 and leaves ₹42,200 outstanding.

## Import CSV files

Use the [F01 headers and examples](specs/features/F01-data-ingestion.md#inputs). Submit one UTF-8 file at a time through the FastAPI docs or curl. Replace the example paths with your own.

```sh
curl -F dataset=invoices -F file=@invoices.csv http://127.0.0.1:8000/api/v1/imports
curl -F dataset=payments -F file=@payments.csv http://127.0.0.1:8000/api/v1/imports
```

Each CSV may contain up to 10 MiB. Each field may contain up to 1,048,576 characters. Enclose fields containing commas, double quotes or newlines in double quotes. Write an embedded quote twice, as in `"Acme ""Retail"", Ltd"`.

A successful upload returns HTTP 201 with counts, including identical rows skipped. An invalid CSV returns HTTP 422 and inserts zero financial records. Correct the reported lines and resubmit the whole file. Empty and header-only files are rejected. Blank currency defaults to INR.

## Run reconciliation

After importing records, request a fresh review snapshot.

```sh
curl -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8000/api/v1/reconciliations
```

The response includes one classification and its explanation per payment, ranked suggestions and review findings. Ambiguous results have a null suggested invoice ID. Runs leave financial records and audit history unchanged.

## Review decisions

Use the [review endpoints](specs/04-api-contract.md#review-actions) in FastAPI's interactive docs. Inspect `GET /api/v1/payments`, `GET /api/v1/invoices` and the reconciliation results at the same revision. Submit the selected pair with that revision to approve or reject it. Use `manual` mode for an eligible unsuggested pair. Refresh after a change or conflict. Undo uses the settlement ID returned by approval.

## Project structure

- `backend/app/main.py` creates the FastAPI application and checks database access at startup.
- `backend/app/database.py` opens the local `backend/reconcileiq.sqlite3` file, creating it on first startup. Each connection enforces foreign keys. Startup initializes the database tables in `backend/app/schema.py`.
- `backend/app/csv_validation.py` validates rows. `backend/app/ingestion.py` classifies duplicates and commits the batch with its audit event.
- `backend/app/reconciliation/` reads one database snapshot and scores candidates using the [F02 rules](specs/features/F02-reconciliation-engine.md).
- `backend/app/review_routes.py` exposes record and decision endpoints. `backend/app/review.py` enforces eligibility and commits each decision with its audit event.
- `backend/app/reporting.py` derives dashboard totals. `backend/app/audit.py` records import and decision events and serves the read-only history.
- In **Activity**, expand **Event details** to inspect the original UTC timestamp, actor, state transition and available approval evidence.
- `backend/tests/` uses temporary SQLite files for API and persistence tests.
- `frontend/src/` contains React components and Tailwind styles. `frontend/vite.config.ts` configures the development server.
- `specs/` contains requirements, architecture and feature acceptance criteria.

## Verify

Run backend tests, type-check and build the frontend, then check the live proxy with both servers running.

```sh
uv run --directory backend pytest
npm run build --prefix frontend
curl --fail http://127.0.0.1:5173/api/v1/health
```

The expected response is `{"status":"ok","database":"connected"}`.

### Browser tests

Run `npm run test:e2e --prefix frontend` after installing the locked dependencies. The suite uses system Chromium at `/usr/bin/chromium` when available. Otherwise run `npx playwright install chromium` from `frontend/` first. Leave ports 5174 and 8011 free. Playwright starts Vite and an isolated backend with a fresh test database for each scenario.
