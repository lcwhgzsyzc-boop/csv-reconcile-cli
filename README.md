# csv-reconcile-cli

**Reconcile Stripe, PayPal, Gumroad, Shopify, or any payment CSV against your bank statement in one command.**

[![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)](#requirements)
[![MIT License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Works offline](https://img.shields.io/badge/network-not%20required-lightgrey)](#privacy)
[![Pro version](https://img.shields.io/badge/Pro-Automation%20Kit%20%249-ff90e8)](https://github.com/lcwhgzsyzc-boop/csv-reconcile-cli/releases)

Stop eyeballing payout exports and bank statements. `reconcile.py` matches transactions by order ID, compares gross amounts and fees, and writes a clean Markdown + CSV summary you can attach to your books or send to your accountant.

```bash
python reconcile.py stripe_payout.csv bank_statement.csv --out-dir reports/
```

```
Report: reports/reconciliation_report.md
CSV:    reports/reconciliation_summary.csv
Clean matches: 3 | Findings: 5
Issues: Amount Mismatch=1, Fee Diff=2, Missing in left=1, Missing in right=1
```

No pandas. No pip install. No API keys. No data leaves your machine.

---

## Why this exists

Marketplace and payment exports rarely agree with the bank:

- A payout groups dozens of orders; the bank shows one net deposit.
- A refund appears in one export but not the other.
- Fees are recorded differently by each platform.
- Currencies, decimal commas, and Excel-mangled IDs create false mismatches.

Most teams solve this with a fragile spreadsheet and 30 minutes of copy-paste every week. This CLI turns it into a repeatable, auditable command.

## Features

- **Zero dependencies** — Python standard library only.
- **Automatic column detection** — recognizes common order, amount, fee, and currency headers.
- **Order-level matching** — compares by order/transaction ID, not row position.
- **Difference detection** — Missing in left, Missing in right, Amount Mismatch, and Fee Diff.
- **Duplicate handling** — sums repeated order IDs before comparing.
- **Robust money parsing** — `$1,234.56`, `(12.30)`, `EUR 9.99`, `12,50`, and negative values.
- **Markdown + CSV output** — human-readable report plus spreadsheet-friendly detail.
- **`--demo` mode** — generate realistic sample data and a working report in seconds.
- **Offline by design** — no telemetry, network calls, or third-party services.

## Requirements

- Python 3.8 or newer.
- That is the entire list.

## Quick start

```bash
git clone https://github.com/lcwhgzsyzc-boop/csv-reconcile-cli
cd csv-reconcile-cli
python reconcile.py --demo
```

The demo creates:

```text
demo_output/
├── input/
│   ├── stripe_orders.csv
│   └── bank_statement.csv
├── reconciliation_report.md
└── reconciliation_summary.csv
```

Open `reconciliation_report.md`. You will see five findings across four orders, including a missing payout, a fee difference, and an amount mismatch.

### Reconcile your own files

```bash
python reconcile.py \
  --left-name "Stripe payout" \
  --right-name "Mercury bank" \
  stripe_payout.csv \
  bank_statement.csv \
  --out-dir reports/november
```

Use a tolerance when FX or rounding creates tiny differences:

```bash
python reconcile.py platform.csv bank.csv --tolerance 0.01
```

Exit with a non-zero status in CI or cron when differences exist:

```bash
python reconcile.py platform.csv bank.csv --fail-on-diff
```

## CLI reference

| Argument | Required | Default | Description |
|---|---:|---|---|
| `LEFT` | yes* | — | First CSV, typically the platform payout/order export. |
| `RIGHT` | yes* | — | Second CSV, typically the bank or ledger export. |
| `--demo` | no | off | Generate sample CSVs and a demo report; ignores LEFT/RIGHT. |
| `--out-dir` | no | `reconciliation_output` | Folder for the Markdown and CSV reports. |
| `--left-name` | no | file name | Friendly label used in the report. |
| `--right-name` | no | file name | Friendly label used in the report. |
| `--tolerance` | no | `0.00` | Maximum allowed absolute amount/fee difference. |
| `--order-column` | no | auto-detected | Explicit order ID column name. |
| `--amount-column` | no | auto-detected | Explicit gross amount column name. |
| `--fee-column` | no | auto-detected | Explicit fee column name. |
| `--currency-column` | no | auto-detected | Explicit currency column name. |
| `--fail-on-diff` | no | off | Exit code `1` when any finding exists. |
| `--version` | no | — | Print version and exit. |

\* Required unless `--demo` is used.

## Automatic column detection

The tool normalizes headers to lowercase snake_case and looks for common aliases:

| Field | Recognized examples |
|---|---|
| Order ID | `order_id`, `order`, `transaction_id`, `charge_id`, `payment_id`, `reference`, `invoice_id`, `id` |
| Amount | `gross`, `amount`, `total`, `order_total`, `subtotal`, `credit`, `value` |
| Fee | `fee`, `fees`, `processing_fee`, `transaction_fee`, `platform_fee`, `stripe_fee`, `paypal_fee`, `gumroad_fee` |
| Currency | `currency`, `currency_code`, `curr` |

If your export uses something unusual, override it:

```bash
python reconcile.py payout.csv bank.csv \
  --order-column "External Reference" \
  --amount-column "Net Proceeds" \
  --fee-column "Processing Fee"
```

## How matching works

1. Reads both CSVs with UTF-8 BOM support.
2. Strips whitespace, quotes, and leading `#` from order IDs.
3. Parses amounts with `Decimal` — never binary floating point.
4. Aggregates duplicate order IDs within each file.
5. Builds the union of order IDs and compares:
   - **Missing in right** — order exists only in the left file.
   - **Missing in left** — order exists only in the right file.
   - **Amount Mismatch** — both exist, but gross amounts differ beyond tolerance.
   - **Fee Diff** — both fees are present and differ beyond tolerance.
6. Writes one row per order ID to CSV and a readable Markdown report.

Fees are only compared when both files provide a fee value. A blank bank fee is not treated as zero.

## Output

### Markdown report

The report contains:

- source row counts and total gross volume
- fee totals and net gross difference
- counts by issue type
- a filterable table of every discrepancy
- clean matches with amounts and currency
- warnings for duplicate IDs, skipped rows, or currency ambiguity

### CSV summary

| status | order_id | left_amount | right_amount | amount_delta | left_fee | right_fee | fee_delta | note |
|---|---|---|---:|---:|---:|---:|---:|---|
| Matched | ORD-1001 | 120.00 | 120.00 | 0.00 | 4.10 | 4.10 | | |
| Amount Mismatch + Fee Diff | ORD-1002 | 75.50 | 70.50 | 5.00 | 2.49 | 2.35 | 0.14 | Gross amount differs... |
| Missing in right | ORD-1003 | 49.00 | | | 1.72 | | | Present in Stripe orders (demo) only. |

## Privacy

`reconcile.py` makes **no network requests**. It opens only the CSV paths you pass, writes only to `--out-dir`, and prints a short console summary. There are no analytics, API keys, or cloud uploads. That makes it suitable for finance data on a locked-down laptop or an air-gapped workstation.

## Common workflows

**Weekly payout check**

```bash
python reconcile.py exports/stripe.csv exports/bank.csv \
  --left-name "Stripe" --right-name "Bank" --out-dir reports/week-48
```

**Month-end audit**

```bash
python reconcile.py orders.csv ledger.csv --tolerance 0.01 --fail-on-diff
```

**Investigate one processor fee**

Export both CSVs, run the tool, and filter `Fee Diff` in `reconciliation_summary.csv`.

## Limitations of the free edition

- Amounts are compared as raw numbers; there is **no currency conversion**.
- No platform-specific field presets beyond the generic aliases above.
- Markdown/CSV only; no interactive dashboard.
- One file pair at a time.

Need those? The **Pro Automation Kit** adds:

- multi-currency FX conversion with an editable rate table
- one-command presets for Stripe, PayPal, Gumroad, Shopify, and Amazon
- a standalone interactive HTML report with filters and search
- batch scanning of an entire folder of payout pairs

### → [Get the Pro Automation Kit — $9](https://github.com/lcwhgzsyzc-boop/csv-reconcile-cli/releases)

One purchase, no subscription. Includes the Pro CLI, editable rates, a demo dataset, and commercial-use license.

## Roadmap

- [ ] Additional bank-specific presets
- [ ] Optional JSON output for downstream pipelines
- [ ] Reconciliation rules for refunds and chargebacks
- [ ] Scheduled run examples for cron and GitHub Actions

Open an issue with a redacted header row if your platform needs a new preset. Never post real customer or payout data in an issue.

## Contributing

1. Fork the repo.
2. Add a test CSV pair using fake IDs and amounts.
3. Keep the tool dependency-free.
4. Run `python reconcile.py --demo`.
5. Open a pull request describing the reconciliation edge case.

## License

MIT © 2026 csv-reconcile-cli contributors. See [LICENSE](LICENSE).

---

Built for indie developers, ecommerce operators, and finance teams who would rather ship than copy-paste spreadsheets.
