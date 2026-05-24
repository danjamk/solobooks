"""Payroll service — record and query payroll runs.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3
from datetime import date


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def record_payroll_run(
    conn: sqlite3.Connection,
    pay_date: date,
    period_start: date,
    period_end: date,
    gross_wages: str,
    employee_fica: str,
    employer_fica: str,
    federal_withholding: str,
    state_withholding: str,
    net_pay: str,
    tax_year: int,
    *,
    sehi_w2_amount: str | None = None,
    retirement_employee_deferral: str | None = None,
    provider_run_id: str | None = None,
    notes: str | None = None,
) -> dict:
    """Record a payroll run. Returns the new row as a dict."""
    _ensure_row_factory(conn)

    if period_start > period_end:
        raise ValueError("period_start must be <= period_end")

    # Guard against duplicate payroll provider imports
    if provider_run_id:
        existing = conn.execute(
            "SELECT id FROM payroll_run WHERE provider_run_id = ?",
            (provider_run_id,),
        ).fetchone()
        if existing:
            raise ValueError(
                f"Payroll run with provider_run_id '{provider_run_id}' "
                f"already exists (id={existing['id']})"
            )
    else:
        existing = conn.execute(
            "SELECT id FROM payroll_run WHERE pay_date = ? AND period_start = ? AND period_end = ?",
            (pay_date.isoformat(), period_start.isoformat(), period_end.isoformat()),
        ).fetchone()
        if existing:
            raise ValueError(
                f"Payroll run already exists for {pay_date} / "
                f"{period_start}–{period_end} (id={existing['id']})"
            )

    cur = conn.execute(
        "INSERT INTO payroll_run "
        "(pay_date, period_start, period_end, gross_wages, employee_fica, "
        " employer_fica, federal_withholding, state_withholding, "
        " sehi_w2_amount, retirement_employee_deferral, net_pay, "
        " provider_run_id, tax_year, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            pay_date.isoformat(),
            period_start.isoformat(),
            period_end.isoformat(),
            gross_wages,
            employee_fica,
            employer_fica,
            federal_withholding,
            state_withholding,
            sehi_w2_amount,
            retirement_employee_deferral,
            net_pay,
            provider_run_id,
            tax_year,
            notes,
        ),
    )
    conn.commit()

    row = conn.execute("SELECT * FROM payroll_run WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_payroll_runs(
    conn: sqlite3.Connection,
    *,
    tax_year: int | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
) -> list[dict]:
    """List payroll runs with optional filters."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if tax_year is not None:
        conditions.append("tax_year = ?")
        params.append(tax_year)
    if period_start:
        conditions.append("pay_date >= ?")
        params.append(period_start.isoformat())
    if period_end:
        conditions.append("pay_date <= ?")
        params.append(period_end.isoformat())

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        f"SELECT * FROM payroll_run {where} ORDER BY pay_date DESC, id DESC",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_payroll_run(
    conn: sqlite3.Connection,
    payroll_run_id: int,
) -> dict:
    """Get a single payroll run by ID."""
    _ensure_row_factory(conn)
    row = conn.execute("SELECT * FROM payroll_run WHERE id = ?", (payroll_run_id,)).fetchone()
    if not row:
        raise ValueError(f"PayrollRun {payroll_run_id} not found")
    return dict(row)
