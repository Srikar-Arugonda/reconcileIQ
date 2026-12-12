
# Technical Architecture

## Architecture Style

Use a modular monolith with a separate frontend and backend.

I want to keep the deployment and infrastructure simple while maintaining separation between business logic, API handlers and persistence.

## Technology Stack

- React and TypeScript for the frontend
- Tailwind CSS for styling
- FastAPI and Python for the backend
- SQLite and SQLAlchemy for persistence
- RapidFuzz for customer name similarity
- Pytest for backend testing

## Backend Modules

- Import service
- Reconciliation engine
- Discrepancy detection
- Review and approval service
- Reporting service
- Audit service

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
