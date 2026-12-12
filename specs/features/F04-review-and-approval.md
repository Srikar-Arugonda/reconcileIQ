# F04 — Review and Approval

**Requirement:** FR-04 | **Priority:** P0 for approval and integrity; P1 for rejection and undo.

## Objective

Give the user control over which suggested matches become confirmed reconciliations. Financial records should remain consistent even if a user repeats an action or approves a stale suggestion.

## User story

As a business owner, I want to inspect the evidence for a match, select the correct invoice, reject an incorrect suggestion or undo a mistake so that my outstanding invoice balance remains accurate.

## Inputs

A transaction ID, selected invoice ID, current matching results, existing reconciliations and rejected pairs. A rejection or reversal may include an optional user note. The MVP uses a single local user; authentication is out of scope.

## Expected behavior

### Review

Show the original bank description, amount, date, proposed invoice details, matching score and reasons. Present competing candidates when a transaction is ambiguous. Show discrepancies and other transactions claiming the same invoice.

### Approve a match

1. The user confirms a suggested candidate or explicitly selects an open invoice of equal amount in manual mode. Strong matches also require approval.
2. The backend reloads the transaction, invoice and current state. Do not trust the client's score, status or claimed eligibility.
3. Check that both records exist, the transaction is not already reconciled, the invoice is outstanding, the amounts are identical, and suggested mode uses a current F02 candidate. Manual mode accepts an eligible pair even without a suggestion. Clear only that pair’s rejection within the approval transaction (BR-11). Ambiguity and competing payments alone do not prevent a deliberate manual choice.
4. Create an active reconciliation linking the transaction and invoice, and record the approval audit event, in a single database transaction.
5. Return the confirmed association and refresh affected recommendations and dashboard totals.

If the exact same pair is already actively approved, return the existing reconciliation without creating a second record or audit event. If either record is already reconciled against a different record, reject the request as a conflict. A stale or ineligible suggestion cannot be approved.

### Reject a suggestion

Reject a specific transaction–invoice pair, not the underlying bank transaction. Persist the rejection so that repeated matching runs do not suggest the same pair. Suppression applies to suggested approval. Explicit manual approval supersedes it. If every otherwise plausible candidate was rejected, show the transaction as `REJECTED` (still unreconciled). If an explicit reference was rejected, do not fall back to unrelated invoices. Repeated rejection of the same pair is a no-op. Rejecting an active approved pair is not permitted; undo the approval first.

### Undo a reconciliation

Reverse an active reconciliation without deleting original financial records or its audit history. Mark the association inactive (or otherwise preserve its historical state), record a reversal event and make both records available to matching again, subject to existing rejections and current eligibility. Undo does not automatically reject the pair or revive a superseded rejection. Repeating an undo for an already reversed reconciliation is a no-op. Do not reverse a bank payment; this only reverses the local association.

### Errors and concurrency

Return readable errors for missing IDs, stale candidates, conflicting approvals, invalid amounts and ineligible actions. The database must independently enforce at most one active reconciliation per transaction and per invoice, including during simultaneous approval attempts. A database uniqueness conflict must roll back the attempted change and produce a conflict response. Do not rely only on frontend state or a pre-insert lookup.

## Outputs

A persisted reconciliation or rejection result, updated states, and an audit event for each successful state change. Failed or repeated no-op requests do not create additional decision events. The client should refresh affected results, rather than calculate authoritative financial totals itself.

## Business rules

- BR-01: Each bank transaction can settle at most one invoice at a time.
- BR-02: Each invoice can have at most one active settlement.
- BR-03: No recommendation is a settlement before user approval.
- BR-04: Normal settlement requires exact amount equality.
- BR-05: Ambiguous recommendations require explicit user selection.
- BR-06: Approved decisions survive matching reruns and repeat imports.
- A decision and its audit event are atomic (F06).
- Derive paid/reconciled states from active associations; avoid independent mutable status fields that can drift.

## Edge cases

- Two requests approve the same pair; two transactions try to settle the same invoice; one transaction tries to settle different invoices.
- A suggestion becomes stale between viewing and approving it.
- User attempts to approve an underpayment, overpayment, rejected pair or already settled invoice.
- Repeated reject/undo requests; application restart after a decision.

## Acceptance criteria

- **F04-AC01:** Approving an eligible candidate creates one active association and updates invoice/payment states and financial totals.
- **F04-AC02:** A user can choose either eligible candidate from an ambiguous result; only the selected invoice becomes paid.
- **F04-AC03:** Attempts to create two active associations for one transaction or invoice fail, including competing approval requests.
- **F04-AC04:** Reject mismatched amounts, stale state changes and suggested approval of a rejected pair. Allow explicit manual approval of an eligible unsuggested or rejected pair. Undo restores eligibility without reviving the rejection.
- **F04-AC05:** Repeated approval of the same active pair does not create another settlement or decision event.
- **F04-AC06:** Rejected pairs stay excluded after matching reruns and restarts; a fully rejected transaction remains unreconciled.
- **F04-AC07:** Undo restores the outstanding balance, preserves previous decision history and makes eligible records available again.
- **F04-AC08:** A failure while recording a decision's audit event rolls back the decision itself.
- **F04-AC09:** An approved association remains unchanged after repeated imports and reconciliation runs.

## Dependencies

F01–F03, database constraints, and minimal audit persistence from F06. Implement the approval path first if time is tight, but retain its integrity checks.

## Out of scope

Automatic or bulk approval, links violating BR-04, undoing a bank transfer, standalone rejection deletion, partial or combined settlement, multi-user permissions.
