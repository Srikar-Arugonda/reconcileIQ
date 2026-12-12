
# Project Requirements

## Functional Requirements

### FR-01: Data Ingestion

The user should be able to upload invoice and bank transaction records through CSV files.

The system should validate the uploaded records and prevent duplicate imports.

### FR-02: Transaction Matching

The system should identify potential invoice matches using:

- Transaction amount
- Invoice reference
- Customer name similarity
- Payment date proximity

Each suggested match should have an explainable score.

### FR-03: Discrepancy Detection

The system should identify:

- Ambiguous matches
- Unmatched payments
- Potential duplicate payments
- Underpayments and overpayments
- Outstanding and overdue invoices

### FR-04: Manual Review

The user should be able to review suggested matches, approve a valid match, reject incorrect suggestions and undo an approved reconciliation.

### FR-05: Dashboard

The application should display:

- Total invoiced amount
- Total received amount
- Total reconciled amount
- Outstanding invoice amount
- Transactions requiring review

### FR-06: Audit History

The system should maintain a history of imports, approvals,
rejections and reversed reconciliations.

## Non-Functional Requirements

- Financial calculations must be accurate.
- Matching decisions must be explainable.
- Repeated imports must not duplicate records.
- Repeated reconciliation runs must preserve user decisions.
- Data must persist across application restarts.
- Core business logic must be independently testable.
- The application must run locally without paid services.

## Business Rules

BR-01: A transaction can settle at most one invoice.

BR-02: An invoice can have at most one active settlement.

BR-03: A suggested match is not a confirmed reconciliation.

BR-04: A payment amount must equal the invoice amount for normal settlement.

BR-05: Ambiguous matches must require human review.

BR-06: Reconciliation must not silently change previously approved matches.

BR-07: Conflicting records with the same identifier must not silently overwrite existing financial data.
