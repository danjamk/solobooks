"""S-Corp financial flow service — distributions, SEHI, estimated taxes.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

JURISDICTIONS = ["FEDERAL", "IL"]
QUARTERS = ["Q1", "Q2", "Q3", "Q4"]


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------


def record_distribution(
    conn: sqlite3.Connection,
    distribution_date: date,
    amount: str,
    tax_year: int,
    *,
    notes: str | None = None,
) -> dict:
    """Record a shareholder distribution."""
    _ensure_row_factory(conn)

    existing = conn.execute(
        "SELECT id FROM distribution WHERE distribution_date = ? AND amount = ? AND tax_year = ?",
        (distribution_date.isoformat(), amount, tax_year),
    ).fetchone()
    if existing:
        raise ValueError(
            f"Distribution already exists for {distribution_date} / ${amount} (id={existing['id']})"
        )

    cur = conn.execute(
        "INSERT INTO distribution (distribution_date, amount, tax_year, notes) VALUES (?, ?, ?, ?)",
        (distribution_date.isoformat(), amount, tax_year, notes),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM distribution WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_distributions(
    conn: sqlite3.Connection,
    *,
    tax_year: int | None = None,
) -> dict:
    """List distributions with running cumulative total."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if tax_year is not None:
        conditions.append("tax_year = ?")
        params.append(tax_year)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        f"SELECT * FROM distribution {where} ORDER BY distribution_date ASC, id ASC",
        params,
    ).fetchall()

    distributions = []
    cumulative = 0.0
    for r in rows:
        d = dict(r)
        cumulative += float(d["amount"])
        d["cumulative_total"] = round(cumulative, 2)
        distributions.append(d)

    return {
        "distributions": distributions,
        "total": round(cumulative, 2),
        "count": len(distributions),
    }


def delete_distribution(
    conn: sqlite3.Connection,
    distribution_id: int,
) -> None:
    """Delete a distribution by ID."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id FROM distribution WHERE id = ?", (distribution_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Distribution {distribution_id} not found")
    conn.execute("DELETE FROM distribution WHERE id = ?", (distribution_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Health Insurance (SEHI)
# ---------------------------------------------------------------------------


def _validate_coverage_month(month: str) -> None:
    if not re.match(r"^\d{4}-\d{2}$", month):
        raise ValueError(f"Invalid coverage_month '{month}' — expected YYYY-MM")


def record_health_insurance_payment(
    conn: sqlite3.Connection,
    coverage_month: str,
    premium_amount: str,
    tax_year: int,
    *,
    business_to_personal_transfer_date: date | None = None,
    provider_pay_date: date | None = None,
    provider_confirmation_ref: str | None = None,
    notes: str | None = None,
) -> dict:
    """Record a monthly health insurance payment."""
    _ensure_row_factory(conn)
    _validate_coverage_month(coverage_month)

    # Check for duplicate coverage month
    existing = conn.execute(
        "SELECT id FROM health_insurance_payment WHERE coverage_month = ?",
        (coverage_month,),
    ).fetchone()
    if existing:
        raise ValueError(f"Payment for {coverage_month} already exists (id={existing['id']})")

    cur = conn.execute(
        "INSERT INTO health_insurance_payment "
        "(coverage_month, premium_amount, tax_year, "
        " business_to_personal_transfer_date, provider_pay_date, "
        " provider_confirmation_ref, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            coverage_month,
            premium_amount,
            tax_year,
            (
                business_to_personal_transfer_date.isoformat()
                if business_to_personal_transfer_date
                else None
            ),
            provider_pay_date.isoformat() if provider_pay_date else None,
            provider_confirmation_ref,
            notes,
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM health_insurance_payment WHERE id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def list_health_insurance_payments(
    conn: sqlite3.Connection,
    *,
    tax_year: int | None = None,
) -> dict:
    """List health insurance payments with annual total."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if tax_year is not None:
        conditions.append("tax_year = ?")
        params.append(tax_year)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        f"SELECT * FROM health_insurance_payment {where} ORDER BY coverage_month ASC",
        params,
    ).fetchall()

    payments = [dict(r) for r in rows]
    total = sum(float(p["premium_amount"]) for p in payments)

    return {
        "payments": payments,
        "total": round(total, 2),
        "count": len(payments),
    }


def delete_health_insurance_payment(
    conn: sqlite3.Connection,
    payment_id: int,
) -> None:
    """Delete a health insurance payment by ID."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id FROM health_insurance_payment WHERE id = ?", (payment_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Health insurance payment {payment_id} not found")
    conn.execute("DELETE FROM health_insurance_payment WHERE id = ?", (payment_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Estimated Tax Payments
# ---------------------------------------------------------------------------


def record_estimated_tax_payment(
    conn: sqlite3.Connection,
    jurisdiction: str,
    tax_year: int,
    quarter: str,
    due_date: date,
    amount: str,
    *,
    paid_date: date | None = None,
    confirmation_ref: str | None = None,
    notes: str | None = None,
) -> dict:
    """Record an estimated tax payment."""
    _ensure_row_factory(conn)

    if jurisdiction not in JURISDICTIONS:
        raise ValueError(f"Invalid jurisdiction '{jurisdiction}' — must be one of {JURISDICTIONS}")
    if quarter not in QUARTERS:
        raise ValueError(f"Invalid quarter '{quarter}' — must be one of {QUARTERS}")

    existing = conn.execute(
        "SELECT id FROM estimated_tax_payment "
        "WHERE jurisdiction = ? AND tax_year = ? AND quarter = ? AND amount = ?",
        (jurisdiction, tax_year, quarter, amount),
    ).fetchone()
    if existing:
        raise ValueError(
            f"Estimated tax payment already exists for {jurisdiction} "
            f"{quarter}/{tax_year} / ${amount} (id={existing['id']})"
        )

    cur = conn.execute(
        "INSERT INTO estimated_tax_payment "
        "(jurisdiction, tax_year, quarter, due_date, amount, "
        " paid_date, confirmation_ref, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            jurisdiction,
            tax_year,
            quarter,
            due_date.isoformat(),
            amount,
            paid_date.isoformat() if paid_date else None,
            confirmation_ref,
            notes,
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM estimated_tax_payment WHERE id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def list_estimated_tax_payments(
    conn: sqlite3.Connection,
    *,
    tax_year: int | None = None,
    jurisdiction: str | None = None,
) -> dict:
    """List estimated tax payments with totals by jurisdiction."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if tax_year is not None:
        conditions.append("tax_year = ?")
        params.append(tax_year)
    if jurisdiction is not None:
        if jurisdiction not in JURISDICTIONS:
            raise ValueError(
                f"Invalid jurisdiction '{jurisdiction}' — must be one of {JURISDICTIONS}"
            )
        conditions.append("jurisdiction = ?")
        params.append(jurisdiction)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        f"SELECT * FROM estimated_tax_payment {where} "
        "ORDER BY tax_year ASC, quarter ASC, jurisdiction ASC",
        params,
    ).fetchall()

    payments = [dict(r) for r in rows]
    total = sum(float(p["amount"]) for p in payments)

    # Subtotals by jurisdiction
    by_jurisdiction: dict[str, float] = {}
    for p in payments:
        j = p["jurisdiction"]
        by_jurisdiction[j] = by_jurisdiction.get(j, 0) + float(p["amount"])

    return {
        "payments": payments,
        "total": round(total, 2),
        "by_jurisdiction": {k: round(v, 2) for k, v in by_jurisdiction.items()},
        "count": len(payments),
    }


def delete_estimated_tax_payment(
    conn: sqlite3.Connection,
    payment_id: int,
) -> None:
    """Delete an estimated tax payment by ID."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id FROM estimated_tax_payment WHERE id = ?", (payment_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Estimated tax payment {payment_id} not found")
    conn.execute("DELETE FROM estimated_tax_payment WHERE id = ?", (payment_id,))
    conn.commit()
