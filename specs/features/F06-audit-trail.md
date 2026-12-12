# F06 — Audit Trail

**Requirement:** FR-06 | **Priority:** P0 for atomic persistence of import and approval events; P1 for complete history display, rejection and reversal events.

## Objective

Maintain a durable history of important reconciliation actions so that users can understand how financial records reached their current state. The audit trail should describe actual state changes, not speculative AI decisions.

## User story

As a business owner, I want to see when data was imported and why a payment was linked to or unlinked from an invoice, so that I can investigate mistakes and track changes.

## Inputs

All import outcomes from F01 and confirmed approval, rejection and undo actions from F04. Optional user notes and the selected candidate's scoring evidence, where available.

## Expected behavior

### Event types

| Event | Required information |
| --- | --- |
| `import` | Import ID, dataset, filename, accepted/rejected/failed outcome and F01 counts |
| `approve` | Reconciliation ID, transaction ID, invoice ID, amount, mode and selected score/reasons when available, null evidence for unsuggested manual approval |
| `reject` | Transaction ID, invoice ID, optional user reason |
| `reverse` | Reconciliation ID, transaction ID, invoice ID, amount, optional user reason |

A reconciliation-run event may be added as a stretch goal; it is not necessary to persist every deterministic recommendation. Do not make engine reruns create duplicate financial records.

### Storage

Each event includes a unique ID, event type, UTC timestamp, actor (a constant such as `local_user` in this MVP), relevant entity identifiers and structured event-specific details. Use integer minor units for monetary amounts. Avoid storing complete CSV files, unnecessary raw bank descriptions or secrets in event payloads.

Event data must preserve the facts at the time of the action. A historical approval should not change when the current matching score changes or the reconciliation is reversed.

### Atomicity and idempotency

- Write successful import and decision events in the same database transaction as their corresponding batch or decision. If event persistence fails, roll back the associated state change.
- Each import attempt, including a validation rejection, gets its own import event, even if all rows are identical duplicates. This records an action, not a new financial record.
- Repeating an approval, rejection or reversal that is already applied is a no-op; do not generate duplicate decision events.
- If the import rolls back, attempt one separate failed import and event transaction, including after a writer lock timeout. Return `AUDIT_FAILED` if the event cannot be confirmed. An uncertain original commit returns `OUTCOME_UNKNOWN` without a second event.
- Failed or rejected API requests are not successful decision events. Do not represent them as completed financial actions.
- Provide no update or delete API for audit records. Reversal adds an event instead of deleting the original approval. This is an application-level append-only history, not a tamper-proof compliance system.

### Retrieval and display

Provide a read endpoint that returns events in reverse chronological order, using event ID as a stable secondary sort key. Show a human-readable summary with event type, timestamp, related IDs and relevant amounts or import counts. Convert timestamps for display as appropriate; store UTC. Return the complete local history, breaking timestamp ties by descending event ID.

## Outputs

Persisted, append-only audit events and a read-only activity list accessible from the dashboard. Historical actions must be distinguishable from the current invoice or transaction state.

## Business rules

- Audit events must reflect committed actions.
- Repeated no-op decision requests must not duplicate audit events.
- Undo must retain the original approval event and add a reversal event.
- Audit data and financial records must remain consistent after an application restart.

## Edge cases

- Import with all duplicate rows; import with valid and invalid rows.
- Repeated approval/rejection/undo requests.
- Failure between a financial state change and audit event persistence.
- Approval followed by reversal followed by a new approval.
- Multiple events with identical timestamps.

## Acceptance criteria

- **F06-AC01:** A successful persisted import creates an event with accurate batch statistics, including skipped duplicates. Validation failures create a rejected import event with zero inserts.
- **F06-AC02:** Approving a match creates exactly one approval event with the associated IDs and amount.
- **F06-AC03:** Repeating a no-op approval, rejection or undo does not duplicate its decision event.
- **F06-AC04:** A reversal preserves the original approval event and appends a reversal event.
- **F06-AC05:** An audit write failure causes its associated financial mutation to roll back.
- **F06-AC06:** Events survive application restart and are retrieved in a stable order.
- **F06-AC07:** The activity view reports actual actions, not hypothetical suggestions or failed approvals as completed actions.
- **F06-AC08:** Rejecting a candidate records the specific pair and preserves the event after matching reruns.

## Dependencies

Database foundation and F01/F04 integration. Define the audit table and a minimal event writer early, before implementing import or approval transactions. Complete the query endpoint and UI integration later.

## Out of scope

Compliance certification, cryptographic tamper evidence, external logging platforms, complete HTTP request logs, authentication and multi-user actor tracking.
