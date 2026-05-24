"""Reconciliation service — monthly reconciliation report.

Compares payroll runs, distributions, health insurance, estimated taxes, and
expenses against bank transactions for a given month. Surfaces
unmatched transactions and summarizes cash flow by category.
"""

from __future__ import annotations

import sqlite3


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def get_monthly_reconciliation(
    conn: sqlite3.Connection,
    year: int,
    month: int,
) -> dict:
    """Generate a monthly reconciliation report.

    Pulls all bank transactions for the month, all entity records
    (payroll, distributions, etc.), and cross-references them.
    """
    _ensure_row_factory(conn)
    month_prefix = f"{year}-{month:02d}"

    # --- Bank transactions for the month ---
    bank_txns = conn.execute(
        "SELECT * FROM bank_transaction WHERE posted_date LIKE ? ORDER BY posted_date ASC, id ASC",
        (f"{month_prefix}%",),
    ).fetchall()
    bank_txns = [dict(r) for r in bank_txns]

    categorized = [t for t in bank_txns if t["confirmed_category"]]
    uncategorized = [t for t in bank_txns if not t["confirmed_category"]]

    # --- Summarize bank transactions by category ---
    by_category: dict[str, dict] = {}
    for t in categorized:
        cat = t["confirmed_category"]
        if cat not in by_category:
            by_category[cat] = {"count": 0, "total": 0.0}
        by_category[cat]["count"] += 1
        by_category[cat]["total"] += float(t["amount"])

    for cat in by_category:
        by_category[cat]["total"] = round(by_category[cat]["total"], 2)

    # --- Payroll runs for the month ---
    payroll_runs = conn.execute(
        "SELECT * FROM payroll_run WHERE pay_date LIKE ?",
        (f"{month_prefix}%",),
    ).fetchall()
    payroll_runs = [dict(r) for r in payroll_runs]

    # Match payroll against bank transactions
    payroll_matched = []
    payroll_unmatched = []
    for pr in payroll_runs:
        matched_txns = [
            t
            for t in bank_txns
            if t["matched_entity_type"] == "payroll_run" and t["matched_entity_id"] == pr["id"]
        ]
        if matched_txns:
            payroll_matched.append(
                {
                    "payroll_run": pr,
                    "bank_transactions": matched_txns,
                }
            )
        else:
            payroll_unmatched.append(pr)

    # --- Distributions for the month ---
    distributions = conn.execute(
        "SELECT * FROM distribution WHERE distribution_date LIKE ?",
        (f"{month_prefix}%",),
    ).fetchall()
    distributions = [dict(r) for r in distributions]

    # --- Health insurance for the month ---
    sehi_payments = conn.execute(
        "SELECT * FROM health_insurance_payment WHERE coverage_month = ?",
        (month_prefix,),
    ).fetchall()
    sehi_payments = [dict(r) for r in sehi_payments]

    # --- Estimated tax payments for the month ---
    est_tax = conn.execute(
        "SELECT * FROM estimated_tax_payment WHERE paid_date LIKE ?",
        (f"{month_prefix}%",),
    ).fetchall()
    est_tax = [dict(r) for r in est_tax]

    # --- Expenses for the month ---
    expenses = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        "WHERE e.incurred_date LIKE ?",
        (f"{month_prefix}%",),
    ).fetchall()
    expenses = [dict(r) for r in expenses]

    # --- Cash flow summary ---
    total_credits = sum(float(t["amount"]) for t in bank_txns if float(t["amount"]) > 0)
    total_debits = sum(float(t["amount"]) for t in bank_txns if float(t["amount"]) < 0)
    net_change = total_credits + total_debits

    # Opening and closing balance from bank data
    opening_balance = None
    closing_balance = None
    if bank_txns:
        # Last transaction chronologically has the most recent balance
        last_txn = bank_txns[-1]
        first_txn = bank_txns[0]
        # Balance in Chase CSV is the running balance after the transaction
        closing_balance = float(last_txn["balance"]) if last_txn["balance"] else None
        # Opening = first transaction's balance minus its amount
        if first_txn["balance"]:
            opening_balance = round(float(first_txn["balance"]) - float(first_txn["amount"]), 2)

    # --- Payroll totals ---
    payroll_summary = None
    if payroll_runs:
        payroll_summary = {
            "count": len(payroll_runs),
            "total_gross": round(sum(float(pr["gross_wages"]) for pr in payroll_runs), 2),
            "total_employer_fica": round(sum(float(pr["employer_fica"]) for pr in payroll_runs), 2),
            "total_net_pay": round(sum(float(pr["net_pay"]) for pr in payroll_runs), 2),
            "matched_count": len(payroll_matched),
            "unmatched_count": len(payroll_unmatched),
        }

    return {
        "month": month_prefix,
        "cash_flow": {
            "total_credits": round(total_credits, 2),
            "total_debits": round(total_debits, 2),
            "net_change": round(net_change, 2),
            "opening_balance": opening_balance,
            "closing_balance": closing_balance,
        },
        "bank_transactions": {
            "total_count": len(bank_txns),
            "categorized_count": len(categorized),
            "uncategorized_count": len(uncategorized),
            "by_category": by_category,
        },
        "uncategorized_transactions": uncategorized,
        "payroll": {
            "summary": payroll_summary,
            "matched": payroll_matched,
            "unmatched": payroll_unmatched,
        },
        "distributions": distributions,
        "sehi_payments": sehi_payments,
        "estimated_tax_payments": est_tax,
        "expenses": expenses,
    }
