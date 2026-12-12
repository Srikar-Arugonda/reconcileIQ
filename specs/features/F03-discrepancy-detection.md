# F03 — Discrepancy Detection

**Requirement:** FR-03 | **Priority:** P0 for ambiguity, competing payments and unmatched payments; P1 for additional discrepancy reporting.

## Objective

Identify financial records that require investigation rather than allowing questionable payments to be treated as settled invoices.

## User story

As a business owner, I want to see why a payment could not be reconciled so that I can prioritize the issues that need my attention.

## Inputs

Invoices, bank transactions, matching results from F02, active reconciliations and rejected pairs from F04, import outcomes from F01, and an `as_of` date for overdue calculations. Default `as_of` is today's local calendar date; tests may supply a fixed date.

## Expected behavior

Detect and expose the following conditions. A transaction can have multiple reason codes; the primary classification follows F02.

| Condition | Detection rule | Expected handling |
| --- | --- | --- |
| Ambiguous invoice | Multiple plausible candidates within the F02 score margin | Show candidates; require manual selection |
| Competing payments | Multiple unreconciled transactions claim the same invoice under F02's conflict rule | Show related transactions; require review |
| Potential duplicate payment | A distinct transaction explicitly references an already settled invoice, or distinct transactions explicitly reference the same invoice, or distinct IDs share the same date, amount and nonblank payer name | Flag as possible duplicate or additional payment; do not discard the transaction |
| Underpayment | A payment explicitly references one known invoice but is less than its amount | Show expected, received and shortfall; block normal settlement |
| Overpayment | A payment explicitly references one known invoice but exceeds its amount | Show expected, received and excess; block normal settlement |
| Multiple references | One transaction contains multiple known invoice IDs | Flag for investigation; block normal settlement under MVP rules |
| Predates invoice | Payment date strictly before a candidate invoice date | Flag the pair for manual review |
| Unmatched payment | No plausible candidate before rejection filtering and no explicit-reference issue | Leave unreconciled; allow investigation |
| Outstanding invoice | No active approved reconciliation | Show as outstanding |
| Overdue invoice | Outstanding and due date is strictly before `as_of` | Show as overdue |
| Duplicate import / conflicting ID | F01 import summary identifies repeated or conflicting external IDs | Show in import history, not as a second financial transaction |

A discrepancy is an observation, not proof of fraud or duplicate charging. Distinct transactions with identical amounts must not be deleted or silently merged.

### Classification and resolution

- Explicit-reference amount mismatches and multiple references block normal settlement; references to an already settled invoice are also ineligible for approval.
- An otherwise valid candidate involved in an ambiguity or competing-payment conflict may be manually approved under F04, subject to current database constraints. The remaining payments must be reevaluated afterward.
- An outstanding invoice stays outstanding until an approval exists. An invoice due today is not yet overdue.
- Recalculate current discrepancy results after imports, reconciliation runs, approvals, rejections and reversals. Do not retain stale flags as if they are current. Historical decisions remain in the audit history.

## Outputs

Return reason code(s), readable explanation, relevant transaction/invoice IDs, and expected/received/difference amounts when applicable. Display discrepancies in the review queue and show outstanding/overdue invoice states on the invoice page.

Reason codes include `PREDATES_INVOICE`, `SETTLED_REFERENCE`, `AMBIGUOUS_CANDIDATES`, `COMPETING_PAYMENTS`, `POTENTIAL_DUPLICATE_PAYMENT`, `UNDERPAYMENT`, `OVERPAYMENT`, `MULTIPLE_REFERENCES`, `NO_ELIGIBLE_MATCH`, `OUTSTANDING`, `OVERDUE`.

## Business rules

- Discrepancy detection must not modify original financial records or create settlements.
- Never infer underpayment or overpayment merely from a weak similarity signal; require one explicit known invoice reference in the MVP.
- A duplicate import is not a duplicate payment. Only the former is excluded from received totals by F01.
- One transaction can have several flags, but count it only once in transaction-level dashboard totals.

## Acceptance criteria

- **F03-AC01:** Two same-customer, same-amount plausible invoices produce an ambiguity flag with both IDs.
- **F03-AC02:** Two distinct transactions claiming the same invoice are flagged and both remain stored. Distinct IDs sharing date, amount and nonblank payer name trigger a potential duplicate flag even without references.
- **F03-AC03:** A payment of INR 9,000 explicitly referencing an INR 10,000 invoice produces an underpayment flag with INR 1,000 shortfall.
- **F03-AC04:** A payment of INR 11,000 explicitly referencing an INR 10,000 invoice produces an overpayment flag with INR 1,000 excess.
- **F03-AC05:** A distinct payment explicitly referencing a settled invoice is flagged and cannot settle that invoice again.
- **F03-AC06:** An unrelated payment stays unmatched; it is not classified as an amount discrepancy without evidence.
- **F03-AC07:** An outstanding invoice due before `as_of` is overdue; an invoice due on `as_of` is not; an approved invoice is neither outstanding nor overdue. A payment before the candidate invoice date triggers `PREDATES_INVOICE`. Payment on that date does not.
- **F03-AC08:** After an approval or reversal, current flags are recalculated and the dashboard does not double-count transactions with multiple flags.
- **F03-AC09:** Multiple known invoice references produce a review flag without a normal settlement suggestion.

## Dependencies

F01, F02 and reconciliation state defined in F04. Display integration is covered by F05.

## Out of scope

Fraud detection, refunds, payment reversals at a bank, allocating partial or bundled payments, automatically correcting imported financial data and anomaly detection using machine learning.
