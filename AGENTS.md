
# Development Guidelines

## Project

ReconcileIQ is a financial reconciliation application for
small businesses.

## Development Workflow

This project follows Spec-Driven Development.

- Read the relevant files in specs/ before implementing.
- Treat approved specifications as the source of truth.
- Identify ambiguities and contradictions before coding.
- Do not introduce features outside the approved scope.
- Do not silently modify requirements during implementation.
- Propose specification changes for review when necessary.
- Implement only the feature or task currently requested.
- Do not start subsequent features automatically.

## Engineering Guidelines

- Prefer simple and maintainable solutions.
- Avoid unnecessary abstractions and infrastructure.
- Keep business logic separate from API and UI logic.
- Represent monetary amounts using integer minor units.
- Enforce financial integrity constraints at the database level.
- Keep matching decisions deterministic and explainable.
- Preserve user-approved reconciliation decisions.

## Testing

- Add tests for business logic and important edge cases.
- Run relevant tests after each implementation task.
- Do not modify tests simply to make failing code pass.
- Report failing tests and known limitations honestly.

## Reporting

After implementing a task, summarize:

1. Requirements implemented.
2. Files changed.
3. Important design decisions.
4. Tests executed and results.
5. Known limitations or unresolved issues.

Wait for review before proceeding to another feature.
