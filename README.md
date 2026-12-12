# ReconcileIQ

Local invoice and bank payment reconciliation. The current scaffold checks connectivity between React, FastAPI and SQLite. The [implementation plan](specs/tasks.md) tracks the financial features.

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

Open [ReconcileIQ](http://127.0.0.1:5173). The starter screen checks `/api/v1/health` through Vite's proxy to port 8000. [FastAPI docs](http://127.0.0.1:8000/docs) list available routes.

## Project structure

- `backend/app/main.py` creates the FastAPI application and checks database access at startup.
- `backend/app/database.py` opens the local `backend/reconcileiq.sqlite3` file, creating it on first startup. Each connection enforces foreign keys. Financial tables are planned in T02.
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
