# CSV Reconciliation Report

> Generated 2026-11-30 14:35 UTC by `reconcile.py` v1.0.0

## Run summary

| Metric | Left | Right |
|---|---:|---:|
| Source | `Stripe orders (demo)` | `Bank statement (demo)` |
| CSV rows read | 6 | 6 |
| Unique order IDs | 6 | 6 |
| Gross total | 1,709.50 | 1,743.50 |
| Fee total | 55.40 | 57.90 |

**Net gross difference (left − right): -34.00**  
**Matched order IDs:** 5 · **Clean matches:** 3 · **Orders with findings:** 4  
**Tolerance:** 0.00

## Issue summary

| Issue | Count |
|---|---:|
| Missing in right | 1 |
| Missing in left | 1 |
| Amount Mismatch | 1 |
| Fee Diff | 2 |

## Differences

| Type | Order ID | Left amount | Right amount | Amount Δ | Left fee | Right fee | Fee Δ | Note |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Amount Mismatch | `ORD-1002` | 75.50 | 70.50 | 5.00 | 2.49 | 2.35 | — | Gross amount differs after applying the tolerance. |
| Fee Diff | `ORD-1002` | 75.50 | 70.50 | 5.00 | 2.49 | 2.35 | 0.14 | Processing/platform fee differs. |
| Missing in right | `ORD-1003` | 49.00 | — | — | 1.72 | — | — | Present in Stripe orders (demo) only. |
| Fee Diff | `ORD-1004` | 200.00 | 200.00 | 0.00 | 6.80 | 8.80 | -2.00 | Processing/platform fee differs. |
| Missing in left | `ORD-1006` | — | 88.00 | — | — | 3.10 | — | Present in Bank statement (demo) only. |

## Clean matches

| Order ID | Left amount | Right amount | Currency |
|---|---:|---:|---|
| `ORD-1001` | 120.00 | 120.00 | USD |
| `ORD-1005` | 1,250.00 | 1,250.00 | USD |
| `ORD-1007` | 15.00 | 15.00 | USD |

## Warnings

- Order ORD-1007: Fee unavailable on one side; fee comparison skipped.

## Notes

- Amounts are compared as gross values. Fees are compared only when both files provide a fee column.
- Duplicate order IDs inside one file are summed before matching.
- This free report performs no currency conversion. Use the Pro Automation Kit for multi-currency FX.
- The CSV summary next to this report contains one row per order ID for spreadsheet review.
