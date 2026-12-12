# ReconcileIQ data model

Draft for review against [requirements](01-requirements.md) and [architecture](02-architecture.md). One local SQLite database serves all modules. The calling service owns one SQLAlchemy transaction. Audit writes use the same session.

## Storage conventions

- Enable SQLite foreign keys on every connection. Use strict tables, explicit non-null columns unless marked optional, and restrictive foreign keys. No cascading deletion of history.
- Source IDs are case-sensitive, nonblank text. Preserve leading zeros. Trim surrounding field whitespace, compare cleaned text exactly, and map absent or empty optional fields to null. Fuzzy normalization applies only to scoring.
- Validate real calendar dates before storage as fixed-width ISO dates. Store event times in UTC. Use one business date per request, proposed timezone `Asia/Kolkata`.
- Parse decimal rupees exactly. Reject excess precision before conversion. Store positive integer paise up to SQLite's signed 64-bit maximum per record. Assume INR when omitted and reject any other currency. Currency is constant across the database.
- Internal IDs are database-generated integers. Expose identifiers and paise as decimal strings in JSON to preserve precision, except that source IDs retain their original text.

## Tables and constraints

### imports

`import_id` primary key, `filename`, `dataset` (invoices or payments), `outcome` (accepted, rejected or failed), `total_rows`, `valid_rows`, `duplicate_rows`, `invalid_rows`, `conflict_rows`, `imported_rows`. Counts are nonnegative integers. Conflict rows are included in invalid rows and cannot exceed them. Only imported rows must always be known when parsing fails. Preserve import metadata unchanged for audit history.

An accepted import requires known counts, zero invalid rows and imported rows equal to valid new rows. Other outcomes require zero imported rows. When known, total equals valid new plus duplicate plus invalid rows. An all-duplicate file succeeds with zero inserts.

### invoices and payments

| Table | Columns and keys |
| --- | --- |
| `invoices` | `invoice_id` primary key, nonblank `customer_name`, `invoice_date`, `due_date` on or after invoice date, `amount_paise`, `import_id` referencing imports |
| `payments` | `transaction_id` primary key, `transaction_date`, optional `payer_name` and `description`, `amount_paise`, `import_id` referencing imports |

Enforce nonblank IDs, positive amounts and date ordering with checks. Add unique keys on each source ID paired with its amount for the composite references below. The importer links new rows only to the corresponding accepted dataset. Block updates and deletes of accepted source rows. Similarities across distinct IDs never impose uniqueness.

### settlements

`settlement_id` primary key, `invoice_id`, `transaction_id`, `amount_paise`, `approved_at`, optional `reversed_at`. A null reversal time means active.

- Composite foreign keys from `(invoice_id, amount_paise)` and `(transaction_id, amount_paise)` to their respective source keys enforce exact equality. The server copies the amount from the invoice.
- Two independent unique partial indexes cover `invoice_id` and `transaction_id` respectively where `reversed_at IS NULL`. A unique pair alone would permit double allocation.
- Block deletion and all updates except setting a previously null reversal time. A later approval creates a new ID. A delayed reversal can only target its original settlement.

### rejections

`invoice_id` and `transaction_id` reference their source tables and form the composite primary key. A row suppresses that pair only. Approval removes the corresponding row. Reversal never recreates it. The audit log retains the original rejection.

### audit_events

`event_id` increasing integer primary key, `occurred_at`, `kind`, optional foreign keys `import_id`, `invoice_id`, `transaction_id`, `settlement_id`, and optional `previous_state`, `new_state`. Enforce the following shapes with checks. Unused references are null. Resolve settlement participants through the immutable settlement identity.

| Kind | Required references | State transition |
| --- | --- | --- |
| import | import | null → accepted, rejected or failed |
| reject | invoice and payment | eligible → rejected |
| approve | settlement | eligible or rejected → active |
| reverse | settlement | active → reversed |

Store `actor` (`local_user`), optional rejection/reversal `note`, approval `mode` and a snapshot of the selected score and signal reasons when available. Expose settlement amounts and import details via their immutable references. Order activity by descending UTC timestamp then descending event ID.

Block updates and deletes with database triggers. Require one import event per import and at most one event per settlement and kind via unique indexes. Services ensure every committed action has its event. Never reuse event IDs.

## Transaction boundaries

Acquire the SQLite writer lock before checking mutable state (for example, `BEGIN IMMEDIATE`). Keep parsing and fuzzy scoring outside the write lock. Commit before reporting success. Under the lock, check for an already active identical pair, existing rejection of the requested pair or already reversed target ID before revision checks. Return existing state without writes in these cases. Require a fresh revision for changes to approval or rejection.

1. **Import (FR-01, BR-07/10).** Parse all readable rows and group by ID. Compare parsed source fields, excluding import metadata. Mark every row in a conflicting group invalid. For identical new rows count the first as new and the rest as duplicates. Recheck against stored rows under the lock. On any validation error commit only the rejected import and event. Otherwise commit the accepted import, all new records and event together. On storage failure roll back everything and attempt a separate failed import and event transaction once rollback is certain. If storage is unavailable report the audit failure explicitly.
2. **Approve (BR-01–06/11).** Check the review revision, both records, exact amount and availability. Require an explicit manual choice for a suppressed pair. Remove that rejection, insert the settlement and append its approval event atomically. A constraint race or failed audit rolls back all changes.
3. **Reject (BR-11).** Verify a current suggestion against the same snapshot used for scoring. Under the lock recheck the revision and eligibility, then insert the rejection and event together.
4. **Reverse (FR-04).** Update only the named active settlement and append its reversal event in one transaction. Zero rows changed means missing or already reversed. Never release a replacement settlement.
5. **Read and reconcile.** Read inputs and revision in one consistent snapshot. The revision is the highest committed event ID, initially zero. Check the revision for new approvals and rejections. This conservative choice can invalidate a review after an unsuccessful import. Refresh before retrying. Reversal uses its unique settlement ID and active-state guard.

## Derived results

Compute suggestions and discrepancies on demand from a snapshot. Pass plain records, active allocations, suppressed pairs and the business date into deterministic functions. Runs write nothing. Restrict suggestions to open equal-amount pairs and exclude rejections. Inspect unequal amounts separately for strongly identified discrepancies. Check duplicate payments across all accepted payments, including allocated ones. Check competing payments after ranking each payment’s candidates under F02. Weights and thresholds belong in the matching feature spec.

Derive invoice and payment status by active settlement existence. An open invoice is overdue only after its due date. Aggregate invoices, payments and active settlements independently in one read snapshot. Use exact integer accumulation even when totals exceed 64 bits. Outstanding equals invoiced minus reconciled. Count unallocated payments once each, including rejected and unmatched cases. Never sum across joined suggestions or flags.
