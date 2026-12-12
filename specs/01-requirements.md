
# Project Requirements

## Functional Requirements

### FR-01: Data Ingestion

Accept UTF-8 CSV files with a header row under the [F01 quoting and size rules](features/F01-data-ingestion.md#inputs). Use `YYYY-MM-DD` dates and decimal rupee amounts with a period as the decimal separator.

| Dataset | Required fields | Optional fields |
| --- | --- | --- |
| Invoices | `invoice_id`, `customer_name`, `invoice_date`, `due_date`, `amount` | `currency` |
| Incoming payments | `transaction_id`, `transaction_date`, `amount` | `payer_name`, `description`, `currency` |

Require nonblank, stable IDs unique within each dataset. Treat IDs as text and preserve leading zeros. Reject missing required values, invalid dates and due dates before the invoice date. Each new invoice starts fully unpaid.

Validate each CSV against itself and stored records before importing. Reject malformed files or missing required headers. Validate every readable row and report all errors together with row numbers and reasons. Summarize total, valid, duplicate, invalid and imported row counts when available.

### FR-02: Transaction Matching

The system should identify potential invoice matches using:

- Transaction amount
- Invoice reference
- Customer name similarity
- Payment date proximity

For identical inputs, produce identical scores and explain each signal's contribution. Define weights and ambiguity thresholds in the matching feature specification.

### FR-03: Discrepancy Detection

The system should identify:

- Ambiguous matches
- Unmatched payments
- Potential duplicate payments
- Underpayments and overpayments
- Outstanding invoices (no active settlement) and overdue invoices (outstanding with a due date before today)
- Payments predating a candidate invoice, flagged for manual review

Require strong identifying evidence, such as an exact invoice reference, to flag an underpayment or overpayment. An amount difference alone is insufficient.

Retain payments with different IDs even when their details match. Flag suspicious similarities for review, including identical dates, amounts and payer details.

### FR-04: Manual Review

Users can review and reject suggestions, approve eligible matches and reverse approvals. They can also select an eligible invoice without a suggestion. Reversal releases both records for future matching.

### FR-05: Dashboard

Calculate totals from accepted records and active settlements only.

| Metric | Calculation |
| --- | --- |
| Total invoiced | Sum of all accepted invoices |
| Total received | Sum of all accepted payments, including suspected duplicates with distinct IDs |
| Total reconciled | Sum of active approved settlements, counted once each |
| Outstanding amount | Total invoiced minus total reconciled |
| Transactions requiring review | Count of distinct unallocated payments, regardless of flag count |

### FR-06: Audit History

Append an event for each import attempt, approval, rejection and reversal. Record the import outcome even when the file fails validation. Include the timestamp, event type, relevant record or import IDs and any previous and resulting states. Preserve earlier events when reversing a settlement. After a confirmed import rollback, attempt a separate failed event even on database contention. If storage prevents confirmation, explicitly report the audit failure. If the original commit is uncertain, instruct the user to check history before retrying.

## Non-Functional Requirements

- Store and calculate monetary values in integer paise. Reconciled totals must never exceed either invoiced or received totals.
- Matching decisions must be explainable.
- Repeated imports must not duplicate records.
- Repeated reconciliation runs must preserve user decisions.
- Data must persist across application restarts.
- Core business logic must be independently testable.
- The application must run locally without paid services.

## Business Rules

BR-01: A transaction can have at most one active settlement.

BR-02: An invoice can have at most one active settlement.

BR-03: Every settlement requires explicit user approval, regardless of match score. Suggestions alone must leave reconciled and outstanding amounts unchanged.

BR-04: Approval requires an unallocated payment and an outstanding invoice with exactly equal amounts.

BR-05: Flag ambiguous matches for manual review even when one candidate scores highest. Only the user may choose which candidate to approve.

BR-06: Every reconciliation run must preserve approved matches until the user explicitly reverses them.

BR-07: Within each record type, skip identical records with the same ID. If any field differs for the same ID, report the conflicting ID and preserve any stored record.

BR-08: Assume INR when currency is omitted. Reject other currencies, zero or negative amounts and amounts with more than two decimal places. Display totals in INR.

BR-09: Flag identified partial payments as underpayments and excess payments as overpayments. Neither may settle or reduce the balance of that invoice, even through manual approval.

BR-10: Import each CSV atomically. Any file error, invalid row or conflicting ID means zero financial records are imported. Otherwise, import all new records and skip identical duplicates under BR-07.

BR-11: Rejecting a suggestion suppresses only that invoice-payment pair across reruns and restarts. Other pairs remain eligible and financial totals stay unchanged. Users may manually select and approve the rejected pair under BR-04. Approval supersedes the rejection, so reversing that approval restores matching eligibility.
