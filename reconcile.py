#!/usr/bin/env python3
"""
reconcile.py - zero-dependency CSV payout/order reconciliation.

Compare two CSV exports (for example, a Stripe payout export and a bank
statement) by order/transaction ID, amount, and fee. Produces a Markdown
report plus a machine-readable CSV summary.

Python 3.8+. No third-party packages.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

VERSION = "1.0.0"
MONEY = Decimal("0.01")

ORDER_ALIASES = (
    "order_id", "orderid", "order_number", "ordernumber", "order",
    "transaction_id", "transactionid", "transaction", "charge_id",
    "payment_id", "payment_reference", "reference", "invoice_id",
    "invoice", "id", "number",
)
AMOUNT_ALIASES = (
    "gross", "amount", "total", "order_total", "gross_amount",
    "amount_gross", "subtotal", "value", "credit", "paid", "total_amount",
    "payment_amount", "net",
)
FEE_ALIASES = (
    "fee", "fees", "processing_fee", "transaction_fee", "platform_fee",
    "gumroad_fee", "stripe_fee", "paypal_fee", "service_fee", "fee_amount",
)
CURRENCY_ALIASES = ("currency", "currency_code", "curr")


class ReconcileError(Exception):
    """A user-facing input or configuration error."""


@dataclass
class Txn:
    order_id: str
    amount: Decimal
    fee: Optional[Decimal] = None
    currency: Optional[str] = None
    rows: int = 1


@dataclass
class Finding:
    issue_type: str
    order_id: str
    left_amount: Optional[Decimal] = None
    right_amount: Optional[Decimal] = None
    amount_delta: Optional[Decimal] = None
    left_fee: Optional[Decimal] = None
    right_fee: Optional[Decimal] = None
    fee_delta: Optional[Decimal] = None
    note: str = ""


@dataclass
class Result:
    left_name: str
    right_name: str
    left_rows: int
    right_rows: int
    left_ids: Set[str]
    right_ids: Set[str]
    findings: List[Finding] = field(default_factory=list)
    clean_ids: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    left_total: Decimal = Decimal("0")
    right_total: Decimal = Decimal("0")
    left_fee_total: Decimal = Decimal("0")
    right_fee_total: Decimal = Decimal("0")
    left_currencies: Set[str] = field(default_factory=set)
    right_currencies: Set[str] = field(default_factory=set)
    left_txns: Dict[str, Txn] = field(default_factory=dict)
    right_txns: Dict[str, Txn] = field(default_factory=dict)

    @property
    def missing_right(self) -> List[str]:
        return sorted(self.left_ids - self.right_ids)

    @property
    def missing_left(self) -> List[str]:
        return sorted(self.right_ids - self.left_ids)


def normalize_header(value: str) -> str:
    value = value.replace("\ufeff", "").strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def clean_order_id(value: str) -> str:
    text = value.replace("\ufeff", "").strip().strip("'").strip('"')
    return text.lstrip("#").strip()


def order_key(value: str) -> str:
    return clean_order_id(value).casefold()


def parse_amount(value: object) -> Optional[Decimal]:
    """Parse '$1,234.50', '(12.30)', 'EUR 9.99', or '12,50'."""
    if value is None:
        return None
    text = str(value).replace("\ufeff", "").strip()
    if not text or text.lower() in {"nan", "none", "null", "-", "n/a"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.replace("\u2212", "-").replace("\u00a0", " ")
    text = re.sub(r"[^\d,.\-+]", "", text)
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if negative:
        amount = -abs(amount)
    return amount.quantize(MONEY, rounding=ROUND_HALF_UP)


def parse_currency(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = re.sub(r"[^A-Za-z]", "", str(value)).upper()
    return text or None


def _pick_column(headers: Iterable[str], aliases: Tuple[str, ...]) -> Optional[str]:
    original = list(headers)
    normalized = {normalize_header(h): h for h in original}
    for alias in aliases:
        if alias in normalized:
            return normalized[alias]
    for alias in aliases:
        for norm, head in normalized.items():
            if len(alias) >= 4 and (norm == alias or norm.endswith("_" + alias) or norm.startswith(alias + "_")):
                return head
    return None


def detect_columns(headers: Iterable[str]) -> Dict[str, Optional[str]]:
    headers = list(headers)
    return {
        "order": _pick_column(headers, ORDER_ALIASES),
        "amount": _pick_column(headers, AMOUNT_ALIASES),
        "fee": _pick_column(headers, FEE_ALIASES),
        "currency": _pick_column(headers, CURRENCY_ALIASES),
    }


def _open_csv(path: Path):
    try:
        return path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise ReconcileError(f"Cannot open {path}: {exc}") from exc


def load_transactions(
    path: Path,
    order_col: Optional[str] = None,
    amount_col: Optional[str] = None,
    fee_col: Optional[str] = None,
    currency_col: Optional[str] = None,
) -> Tuple[Dict[str, Txn], int, List[str], Set[str]]:
    """Return aggregated transactions keyed by case-folded order ID."""
    if not path.is_file():
        raise ReconcileError(f"CSV file not found: {path}")
    warnings: List[str] = []
    with _open_csv(path) as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ReconcileError(f"{path.name} is empty or has no header row.")
        headers = list(reader.fieldnames)
        detected = detect_columns(headers)
        order_col = order_col or detected["order"]
        amount_col = amount_col or detected["amount"]
        fee_col = fee_col or detected["fee"]
        currency_col = currency_col or detected["currency"]
        if not order_col or not amount_col:
            raise ReconcileError(
                f"{path.name}: could not detect order and amount columns. "
                f"Use --order-column/--amount-column. Headers: {', '.join(headers)}"
            )
        if order_col not in headers or amount_col not in headers:
            raise ReconcileError(f"{path.name}: specified column not found in header.")
        if fee_col and fee_col not in headers:
            raise ReconcileError(f"{path.name}: fee column '{fee_col}' not found.")
        if currency_col and currency_col not in headers:
            raise ReconcileError(f"{path.name}: currency column '{currency_col}' not found.")

        txns: Dict[str, Txn] = {}
        duplicates = 0
        skipped = 0
        currencies: Set[str] = set()
        row_count = 0

        for line_number, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            row_count += 1
            raw_id = clean_order_id(row.get(order_col, "") or "")
            if not raw_id:
                skipped += 1
                continue
            amount = parse_amount(row.get(amount_col))
            if amount is None:
                skipped += 1
                continue
            fee = parse_amount(row.get(fee_col)) if fee_col else None
            currency = parse_currency(row.get(currency_col)) if currency_col else None
            if currency:
                currencies.add(currency)
            key = order_key(raw_id)
            if key in txns:
                duplicates += 1
                txns[key].amount += amount
                if fee is not None:
                    txns[key].fee = (txns[key].fee or Decimal("0")) + fee
                if currency and not txns[key].currency:
                    txns[key].currency = currency
                txns[key].rows += 1
            else:
                txns[key] = Txn(order_id=raw_id, amount=amount, fee=fee, currency=currency)

    if skipped:
        warnings.append(f"{path.name}: skipped {skipped} row(s) with a missing ID or unparseable amount.")
    if duplicates:
        warnings.append(
            f"{path.name}: merged {duplicates} duplicate order ID row(s); amounts and fees were summed."
        )
    if len(currencies) > 1:
        warnings.append(
            f"{path.name}: multiple currencies detected ({', '.join(sorted(currencies))}); "
            "the free edition compares numeric amounts without FX conversion."
        )
    return txns, row_count, warnings, currencies


def reconcile_data(
    left: Dict[str, Txn],
    right: Dict[str, Txn],
    left_name: str,
    right_name: str,
    left_rows: int,
    right_rows: int,
    left_currencies: Set[str],
    right_currencies: Set[str],
    tolerance: Decimal,
) -> Result:
    result = Result(
        left_name=left_name,
        right_name=right_name,
        left_rows=left_rows,
        right_rows=right_rows,
        left_ids=set(left),
        right_ids=set(right),
        left_currencies=left_currencies,
        right_currencies=right_currencies,
        left_txns=left,
        right_txns=right,
    )
    result.left_total = sum((t.amount for t in left.values()), Decimal("0"))
    result.right_total = sum((t.amount for t in right.values()), Decimal("0"))
    result.left_fee_total = sum((t.fee or Decimal("0") for t in left.values()), Decimal("0"))
    result.right_fee_total = sum((t.fee or Decimal("0") for t in right.values()), Decimal("0"))

    for key in sorted(result.left_ids - result.right_ids):
        txn = left[key]
        result.findings.append(
            Finding(
                "Missing in right", key, left_amount=txn.amount, left_fee=txn.fee,
                note=f"Present in {left_name} only.",
            )
        )
    for key in sorted(result.right_ids - result.left_ids):
        txn = right[key]
        result.findings.append(
            Finding(
                "Missing in left", key, right_amount=txn.amount, right_fee=txn.fee,
                note=f"Present in {right_name} only.",
            )
        )

    for key in sorted(result.left_ids & result.right_ids):
        left_txn, right_txn = left[key], right[key]
        amount_delta = (left_txn.amount - right_txn.amount).quantize(MONEY)
        clean = True
        note_parts: List[str] = []
        if abs(amount_delta) > tolerance:
            clean = False
            result.findings.append(
                Finding(
                    "Amount Mismatch", key, left_txn.amount, right_txn.amount,
                    amount_delta, left_txn.fee, right_txn.fee,
                    note="Gross amount differs after applying the tolerance.",
                )
            )
        if left_txn.fee is not None and right_txn.fee is not None:
            fee_delta = (left_txn.fee - right_txn.fee).quantize(MONEY)
            if abs(fee_delta) > tolerance:
                clean = False
                result.findings.append(
                    Finding(
                        "Fee Diff", key, left_txn.amount, right_txn.amount,
                        amount_delta, left_txn.fee, right_txn.fee, fee_delta,
                        note="Processing/platform fee differs.",
                    )
                )
        elif left_txn.fee is None and right_txn.fee is None:
            pass
        else:
            note_parts.append("Fee unavailable on one side; fee comparison skipped.")
        if left_txn.currency and right_txn.currency and left_txn.currency != right_txn.currency:
            note_parts.append(f"Currency differs ({left_txn.currency} vs {right_txn.currency}); no FX conversion.")
        if note_parts:
            result.warnings.append(f"Order {left_txn.order_id}: " + " ".join(note_parts))
        if clean:
            result.clean_ids.append(key)

    if result.left_currencies and result.right_currencies:
        overlap = result.left_currencies & result.right_currencies
        if not overlap:
            result.warnings.append(
                "The two files have no currency code in common. Amounts are compared as raw numbers."
            )
    return result


def money(value: Optional[Decimal]) -> str:
    return "—" if value is None else f"{value:,.2f}"


def display_id(result: Result, key: str) -> str:
    txn = result.left_txns.get(key) or result.right_txns.get(key)
    return txn.order_id if txn else key


def md(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def issue_counts(result: Result) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for finding in result.findings:
        counts[finding.issue_type] = counts.get(finding.issue_type, 0) + 1
    return counts


def status_for_order(result: Result, key: str) -> Tuple[str, str]:
    found = [f for f in result.findings if f.order_id == key]
    if not found:
        return "Matched", ""
    labels: List[str] = []
    for f in found:
        if f.issue_type not in labels:
            labels.append(f.issue_type)
    return " + ".join(labels), " ".join(f.note for f in found if f.note)


def build_markdown(result: Result, tolerance: Decimal) -> str:
    counts = issue_counts(result)
    matched = len(result.left_ids & result.right_ids)
    clean = len(result.clean_ids)
    total_delta = result.left_total - result.right_total
    lines = [
        "# CSV Reconciliation Report",
        "",
        f"> Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by `reconcile.py` v{VERSION}",
        "",
        "## Run summary",
        "",
        "| Metric | Left | Right |",
        "|---|---:|---:|",
        f"| Source | `{md(result.left_name)}` | `{md(result.right_name)}` |",
        f"| CSV rows read | {result.left_rows} | {result.right_rows} |",
        f"| Unique order IDs | {len(result.left_ids)} | {len(result.right_ids)} |",
        f"| Gross total | {money(result.left_total)} | {money(result.right_total)} |",
        f"| Fee total | {money(result.left_fee_total)} | {money(result.right_fee_total)} |",
        "",
        f"**Net gross difference (left − right): {money(total_delta)}**  ",
        f"**Matched order IDs:** {matched} · **Clean matches:** {clean} · "
        f"**Orders with findings:** {len({f.order_id for f in result.findings})}  ",
        f"**Tolerance:** {money(tolerance)}",
        "",
        "## Issue summary",
        "",
        "| Issue | Count |",
        "|---|---:|",
        f"| Missing in right | {counts.get('Missing in right', 0)} |",
        f"| Missing in left | {counts.get('Missing in left', 0)} |",
        f"| Amount Mismatch | {counts.get('Amount Mismatch', 0)} |",
        f"| Fee Diff | {counts.get('Fee Diff', 0)} |",
        "",
        "## Differences",
        "",
    ]
    if not result.findings:
        lines.append("No discrepancies found. The two exports reconcile within tolerance. ✅")
    else:
        lines.extend([
            "| Type | Order ID | Left amount | Right amount | Amount Δ | Left fee | Right fee | Fee Δ | Note |",
            "|---|---|---:|---:|---:|---:|---:|---:|---|",
        ])
        for f in sorted(result.findings, key=lambda x: (x.order_id, x.issue_type)):
            lines.append(
                f"| {md(f.issue_type)} | `{md(display_id(result, f.order_id))}` | {money(f.left_amount)} | "
                f"{money(f.right_amount)} | {money(f.amount_delta)} | {money(f.left_fee)} | "
                f"{money(f.right_fee)} | {money(f.fee_delta)} | {md(f.note)} |"
            )

    lines.extend(["", "## Clean matches", ""])
    if result.clean_ids:
        lines.extend(["| Order ID | Left amount | Right amount | Currency |", "|---|---:|---:|---|"])
        for key in result.clean_ids:
            left_txn = result.left_txns[key]
            right_txn = result.right_txns[key]
            currency = left_txn.currency or right_txn.currency or "—"
            lines.append(
                f"| `{md(display_id(result, key))}` | {money(left_txn.amount)} | "
                f"{money(right_txn.amount)} | {md(currency)} |"
            )
    else:
        lines.append("No clean matches.")
    lines.extend([
        "",
        "## Warnings",
        "",
    ])
    if result.warnings:
        lines.extend(f"- {w}" for w in result.warnings)
    else:
        lines.append("None.")
    lines.extend([
        "",
        "## Notes",
        "",
        "- Amounts are compared as gross values. Fees are compared only when both files provide a fee column.",
        "- Duplicate order IDs inside one file are summed before matching.",
        "- This free report performs no currency conversion. Use the Pro Automation Kit for multi-currency FX.",
        "- The CSV summary next to this report contains one row per order ID for spreadsheet review.",
        "",
    ])
    return "\n".join(lines)


def write_reports(result: Result, out_dir: Path, tolerance: Decimal) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "reconciliation_report.md"
    csv_path = out_dir / "reconciliation_summary.csv"
    md_path.write_text(build_markdown(result, tolerance), encoding="utf-8")

    all_ids = sorted(result.left_ids | result.right_ids, key=lambda k: (k not in result.left_ids, k))
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "status", "order_id", "left_amount", "right_amount", "amount_delta",
            "left_fee", "right_fee", "fee_delta", "note",
        ])
        for key in all_ids:
            status, note = status_for_order(result, key)
            matching = [f for f in result.findings if f.order_id == key]
            left_amount = next((f.left_amount for f in matching if f.left_amount is not None), None)
            right_amount = next((f.right_amount for f in matching if f.right_amount is not None), None)
            left_fee = next((f.left_fee for f in matching if f.left_fee is not None), None)
            right_fee = next((f.right_fee for f in matching if f.right_fee is not None), None)
            amount_delta = next((f.amount_delta for f in matching if f.amount_delta is not None), None)
            fee_delta = next((f.fee_delta for f in matching if f.fee_delta is not None), None)
            if status == "Matched":
                left_amount = result.left_txns[key].amount
                right_amount = result.right_txns[key].amount
                left_fee = result.left_txns[key].fee
                right_fee = result.right_txns[key].fee
                amount_delta = Decimal("0.00")
                fee_delta = None
            writer.writerow([
                status, display_id(result, key),
                "" if left_amount is None else f"{left_amount:.2f}",
                "" if right_amount is None else f"{right_amount:.2f}",
                "" if amount_delta is None else f"{amount_delta:.2f}",
                "" if left_fee is None else f"{left_fee:.2f}",
                "" if right_fee is None else f"{right_fee:.2f}",
                "" if fee_delta is None else f"{fee_delta:.2f}",
                note,
            ])
    return md_path, csv_path


def run_reconciliation(
    left_path: Path,
    right_path: Path,
    out_dir: Path,
    left_name: Optional[str] = None,
    right_name: Optional[str] = None,
    tolerance: Decimal = Decimal("0.00"),
    cols: Optional[Dict[str, Optional[str]]] = None,
) -> Tuple[Result, Path, Path]:
    cols = cols or {}
    left, left_rows, l_warn, l_cur = load_transactions(
        left_path, cols.get("order"), cols.get("amount"), cols.get("fee"), cols.get("currency")
    )
    right, right_rows, r_warn, r_cur = load_transactions(
        right_path, cols.get("order"), cols.get("amount"), cols.get("fee"), cols.get("currency")
    )
    result = reconcile_data(
        left, right,
        left_name or left_path.name,
        right_name or right_path.name,
        left_rows, right_rows, l_cur, r_cur, tolerance,
    )
    result.warnings = l_warn + r_warn + result.warnings
    md_path, csv_path = write_reports(result, out_dir, tolerance)
    return result, md_path, csv_path


def write_demo_data(root: Path) -> Tuple[Path, Path]:
    input_dir = root / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    left = input_dir / "stripe_orders.csv"
    right = input_dir / "bank_statement.csv"
    left.write_text(
        "order_id,gross,fee,currency\n"
        "ORD-1001,120.00,4.10,USD\n"
        "ORD-1002,75.50,2.49,USD\n"
        "ORD-1003,49.00,1.72,USD\n"
        "ORD-1004,200.00,6.80,USD\n"
        "ORD-1005,\"1,250.00\",39.55,USD\n"
        "ORD-1007,15.00,0.74,USD\n",
        encoding="utf-8",
    )
    right.write_text(
        "reference,gross,fee,currency\n"
        "ORD-1001,120.00,4.10,USD\n"
        "ORD-1002,70.50,2.35,USD\n"
        "ORD-1004,200.00,8.80,USD\n"
        "ORD-1005,1250.00,39.55,USD\n"
        "ORD-1006,88.00,3.10,USD\n"
        "ORD-1007,15.00,,USD\n",
        encoding="utf-8",
    )
    return left, right


def parse_decimal(value: str) -> Decimal:
    try:
        return Decimal(value).quantize(MONEY)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("must be a decimal number") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcile two CSV exports by order ID, amount, and fee. Zero dependencies.",
        epilog="Example: python reconcile.py stripe.csv bank.csv --out-dir report",
    )
    parser.add_argument("left", nargs="?", help="First CSV (for example, platform payout export)")
    parser.add_argument("right", nargs="?", help="Second CSV (for example, bank statement)")
    parser.add_argument("--demo", action="store_true", help="Generate sample CSVs and a demo report")
    parser.add_argument("--out-dir", default="reconciliation_output", help="Directory for report files")
    parser.add_argument("--left-name", help="Friendly label for the left file")
    parser.add_argument("--right-name", help="Friendly label for the right file")
    parser.add_argument("--tolerance", type=parse_decimal, default=Decimal("0.00"),
                        help="Allowed absolute difference per amount/fee (default: 0.00)")
    parser.add_argument("--order-column", help="Override order ID column name")
    parser.add_argument("--amount-column", help="Override gross amount column name")
    parser.add_argument("--fee-column", help="Override fee column name")
    parser.add_argument("--currency-column", help="Override currency column name")
    parser.add_argument("--fail-on-diff", action="store_true", help="Exit 1 when differences are found")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.demo:
            out_dir = Path(args.out_dir) if args.out_dir != "reconciliation_output" else Path("demo_output")
            left, right = write_demo_data(out_dir)
            result, md_path, csv_path = run_reconciliation(
                left, right, out_dir,
                "Stripe orders (demo)", "Bank statement (demo)", args.tolerance,
            )
            print(f"Demo data: {left.parent}")
            print(f"Report:    {md_path}")
            print(f"CSV:       {csv_path}")
            print(f"Findings:  {len(result.findings)} across {len({f.order_id for f in result.findings})} order(s)")
            return 0
        if not args.left or not args.right:
            build_parser().error("provide LEFT and RIGHT CSV paths, or use --demo")
        cols = {
            "order": args.order_column,
            "amount": args.amount_column,
            "fee": args.fee_column,
            "currency": args.currency_column,
        }
        result, md_path, csv_path = run_reconciliation(
            Path(args.left), Path(args.right), Path(args.out_dir),
            args.left_name, args.right_name, args.tolerance, cols,
        )
        counts = issue_counts(result)
        print(f"Report: {md_path}")
        print(f"CSV:    {csv_path}")
        print(f"Clean matches: {len(result.clean_ids)} | Findings: {len(result.findings)}")
        if counts:
            print("Issues: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        if args.fail_on_diff and result.findings:
            return 1
        return 0
    except ReconcileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
