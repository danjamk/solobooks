"""Analytics service — dashboard stats, P&L, effective rate.

Read-only queries that aggregate across tables. No mutations here.
"""

from __future__ import annotations

import sqlite3
from datetime import date


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def _period_start(period: str) -> str:
    """Convert period shorthand to ISO date string."""
    today = date.today()
    if period == "ytd":
        return date(today.year, 1, 1).isoformat()
    if period == "mtd":
        return today.replace(day=1).isoformat()
    if period == "q1":
        return date(today.year, 1, 1).isoformat()
    if period == "q2":
        return date(today.year, 4, 1).isoformat()
    if period == "q3":
        return date(today.year, 7, 1).isoformat()
    if period == "q4":
        return date(today.year, 10, 1).isoformat()
    if period == "last_year":
        return date(today.year - 1, 1, 1).isoformat()
    if period == "all":
        return "2000-01-01"
    # Default: YTD
    return date(today.year, 1, 1).isoformat()


def _period_end(period: str) -> str:
    """Return period end date as ISO string."""
    today = date.today()
    if period == "last_year":
        return date(today.year - 1, 12, 31).isoformat()
    if period == "q1":
        return date(today.year, 3, 31).isoformat()
    if period == "q2":
        return date(today.year, 6, 30).isoformat()
    if period == "q3":
        return date(today.year, 9, 30).isoformat()
    if period == "q4":
        return date(today.year, 12, 31).isoformat()
    return today.isoformat()


def _weeks_in_range(start: str, end: str) -> float:
    """Return number of weeks between two ISO date strings, minimum 1."""
    d_start = date.fromisoformat(start)
    d_end = date.fromisoformat(end)
    days = (d_end - d_start).days + 1
    return max(days / 7.0, 1.0)


def get_dashboard_stats(
    conn: sqlite3.Connection,
    *,
    period: str = "ytd",
    client_ids: list[int] | None = None,
) -> dict:
    """Dashboard summary: hours, revenue, averages, uninvoiced.

    period: ytd, mtd, q1-q4, last_year, all
    """
    _ensure_row_factory(conn)
    ps = _period_start(period)
    pe = _period_end(period)
    weeks = _weeks_in_range(ps, pe)

    cf = ""
    cp: list = []
    if client_ids:
        placeholders = ",".join("?" * len(client_ids))
        cf = f" AND client_id IN ({placeholders})"
        cp = list(client_ids)

    total_hours = conn.execute(
        "SELECT ROUND(COALESCE(SUM(hours), 0), 2) FROM time_entry "
        f"WHERE entry_date >= ? AND entry_date <= ? {cf}",
        [ps, pe, *cp],
    ).fetchone()[0]

    total_revenue = conn.execute(
        "SELECT COALESCE(SUM(total), 0) FROM invoice "
        f"WHERE invoice_date >= ? AND invoice_date <= ? "
        f"AND status != 'VOIDED' {cf}",
        [ps, pe, *cp],
    ).fetchone()[0]

    total_expenses = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM expense "
        f"WHERE incurred_date >= ? AND incurred_date <= ? {cf}",
        [ps, pe, *cp],
    ).fetchone()[0]

    avg_weekly = round(float(total_hours) / weeks, 1) if total_hours else 0

    # Uninvoiced summary
    uninvoiced = conn.execute(
        "SELECT c.name AS client_name, "
        "  ROUND(COALESCE(SUM(te.hours), 0), 2) AS hours, "
        "  ROUND(COALESCE(SUM(te.hours * r.hourly_rate), 0), 0) AS amount, "
        "  MIN(te.entry_date) AS first_date, "
        "  MAX(te.entry_date) AS last_date, "
        "  c.cadence "
        "FROM time_entry te "
        "JOIN client c ON te.client_id = c.id "
        "JOIN rate r ON r.client_id = te.client_id "
        "WHERE te.invoice_id IS NULL AND te.billable = 1 "
        "AND te.is_written_off = 0 "
        "GROUP BY c.id HAVING SUM(te.hours) > 0 "
        "ORDER BY amount DESC",
    ).fetchall()

    return {
        "period": period,
        "period_start": ps,
        "period_end": pe,
        "total_hours": float(total_hours),
        "total_revenue": float(total_revenue),
        "total_expenses": float(total_expenses),
        "avg_weekly_hours": avg_weekly,
        "uninvoiced": [dict(r) for r in uninvoiced],
    }


def get_revenue_by_client(
    conn: sqlite3.Connection,
    *,
    start: date | None = None,
    end: date | None = None,
) -> list[dict]:
    """Revenue breakdown by client for a date range.

    Revenue is computed from time entries × rates (work performed),
    not from invoice totals (which reflect billing date).
    """
    _ensure_row_factory(conn)
    today = date.today()
    s = (start or date(today.year, 1, 1)).isoformat()
    e = (end or today).isoformat()

    rows = conn.execute(
        "SELECT c.name AS client_name, "
        "  ROUND(COALESCE(SUM(te.hours), 0), 2) AS hours, "
        "  ROUND(COALESCE(SUM(te.hours * r.hourly_rate), 0), 2) AS revenue "
        "FROM time_entry te "
        "JOIN client c ON te.client_id = c.id "
        "JOIN rate r ON r.client_id = te.client_id "
        "WHERE te.entry_date >= ? AND te.entry_date <= ? "
        "  AND te.billable = 1 AND te.is_written_off = 0 "
        "GROUP BY c.id "
        "ORDER BY revenue DESC",
        (s, e),
    ).fetchall()

    return [dict(r) for r in rows]


def get_effective_rate(
    conn: sqlite3.Connection,
    *,
    client_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Effective hourly rate = total revenue / total hours.

    Optionally filtered by client and date range.
    """
    _ensure_row_factory(conn)
    today = date.today()
    s = (start or date(today.year, 1, 1)).isoformat()
    e = (end or today).isoformat()

    cf = ""
    cp: list = []
    if client_id:
        cf = " AND te.client_id = ?"
        cp = [client_id]

    row = conn.execute(
        "SELECT "
        "  ROUND(COALESCE(SUM(te.hours), 0), 2) AS total_hours, "
        "  ROUND(COALESCE(SUM(te.hours * r.hourly_rate), 0), 2) AS total_revenue "
        "FROM time_entry te "
        "JOIN rate r ON r.client_id = te.client_id "
        f"WHERE te.entry_date >= ? AND te.entry_date <= ? "
        f"  AND te.billable = 1 AND te.is_written_off = 0 {cf}",
        [s, e, *cp],
    ).fetchone()

    hours = float(row["total_hours"])
    revenue = float(row["total_revenue"])
    effective = round(revenue / hours, 2) if hours > 0 else 0

    result = {
        "period_start": s,
        "period_end": e,
        "total_hours": hours,
        "total_revenue": revenue,
        "effective_rate": effective,
    }
    if client_id:
        client = conn.execute("SELECT name FROM client WHERE id = ?", (client_id,)).fetchone()
        result["client"] = client["name"] if client else str(client_id)

    return result


def get_pnl_summary(
    conn: sqlite3.Connection,
    *,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Simple P&L: revenue (from invoices) minus expenses."""
    _ensure_row_factory(conn)
    today = date.today()
    s = (start or date(today.year, 1, 1)).isoformat()
    e = (end or today).isoformat()

    # Revenue from paid/submitted invoices
    rev_row = conn.execute(
        "SELECT COALESCE(SUM(total), 0) AS total "
        "FROM invoice "
        "WHERE invoice_date >= ? AND invoice_date <= ? "
        "AND status IN ('SUBMITTED', 'PAID')",
        (s, e),
    ).fetchone()

    # Revenue by status
    by_status = conn.execute(
        "SELECT status, COALESCE(SUM(total), 0) AS total "
        "FROM invoice "
        "WHERE invoice_date >= ? AND invoice_date <= ? "
        "AND status != 'VOIDED' "
        "GROUP BY status",
        (s, e),
    ).fetchall()

    # Total expenses
    exp_row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total "
        "FROM expense "
        "WHERE incurred_date >= ? AND incurred_date <= ?",
        (s, e),
    ).fetchone()

    # Expenses by category
    by_category = conn.execute(
        "SELECT COALESCE(category, 'Uncategorized') AS category, "
        "  ROUND(SUM(amount), 2) AS total "
        "FROM expense "
        "WHERE incurred_date >= ? AND incurred_date <= ? "
        "GROUP BY category ORDER BY total DESC",
        (s, e),
    ).fetchall()

    revenue = float(rev_row["total"])
    expenses = float(exp_row["total"])

    return {
        "period_start": s,
        "period_end": e,
        "revenue": revenue,
        "expenses": expenses,
        "net_income": round(revenue - expenses, 2),
        "revenue_by_status": {r["status"]: float(r["total"]) for r in by_status},
        "expenses_by_category": [dict(r) for r in by_category],
    }
