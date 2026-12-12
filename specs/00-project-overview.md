
# ReconcileIQ

## Problem Statement

So small businesses maintain invoices for their customers and receive payments through bank transfers. It is often difficult to manually identify which bank transaction corresponds to which invoice.

Bank transaction descriptions may not contain invoice IDs, customer names may be inconsistent, and multiple invoices may have the same amount.

Incorrectly matching a payment can lead to inaccurate financial records.

## Objective

Build an application that helps small businesses reconcile incoming bank payments against outstanding invoices.

The system should suggest matches, explain why a match was suggested, and flag uncertain cases for manual review.

## Target Users

- Small business owners
- Accountants
- Finance operations teams

## Expected Workflow

1. User uploads invoice records and bank transactions.
2. System validates and stores the data.
3. User runs the reconciliation process.
4. System identifies possible matches and discrepancies.
5. User reviews and approves appropriate matches.
6. Dashboard displays reconciled and outstanding amounts.

## MVP Scope

- CSV-based data ingestion
- Rule-based and fuzzy matching
- Explainable match recommendations
- Ambiguity and discrepancy detection
- Manual review and approval
- Financial summary dashboard
- Audit history

## Out of Scope

- Real bank integrations
- Authentication and multiple users
- Multiple currencies
- Partial and combined payment settlement
- Full accounting system
- Cloud deployment

## Success Criteria

A user should be able to upload both datasets, understand the suggested matches, resolve ambiguous cases, and view accurate financial totals.

Repeated imports and reconciliation runs should not produce duplicate financial records.
