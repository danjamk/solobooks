"""Time entry service — CRUD for time_entry rows.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def _default_consultant_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if not row:
        raise ValueError("No consultant found")
    return row["id"]


def list_time_entries(
    conn: sqlite3.Connection,
    *,
    client_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
    invoiced: str = "all",  # "yes" | "no" | "all"
) -> list[dict]:
    """List time entries with optional filters.

    Returns dicts with client_name and invoice_number joined in.
    """
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if client_id:
        conditions.append("te.client_id = ?")
        params.append(client_id)
    if start:
        conditions.append("te.entry_date >= ?")
        params.append(start.isoformat())
    if end:
        conditions.append("te.entry_date <= ?")
        params.append(end.isoformat())
    if invoiced == "no":
        conditions.append("te.invoice_id IS NULL")
        conditions.append("te.is_written_off = 0")
    elif invoiced == "yes":
        conditions.append("te.invoice_id IS NOT NULL")
    elif invoiced == "written_off":
        conditions.append("te.is_written_off = 1")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        "SELECT te.*, c.name AS client_name, "
        "  i.invoice_number "
        "FROM time_entry te "
        "JOIN client c ON te.client_id = c.id "
        "LEFT JOIN invoice i ON te.invoice_id = i.id "
        f"{where} "
        "ORDER BY te.entry_date DESC, te.id DESC",
        params,
    ).fetchall()

    return [dict(r) for r in rows]


def create_time_entry(
    conn: sqlite3.Connection,
    entry_date: date,
    client_id: int,
    hours: str,
    *,
    details: str | None = None,
    billable: bool = True,
    project_id: int | None = None,
) -> dict:
    """Create a time entry. Returns the new row as a dict."""
    _ensure_row_factory(conn)
    consultant_id = _default_consultant_id(conn)

    # Validate client exists
    client = conn.execute("SELECT id FROM client WHERE id = ?", (client_id,)).fetchone()
    if not client:
        raise ValueError(f"Client {client_id} not found")

    if project_id:
        proj = conn.execute(
            "SELECT id FROM project WHERE id = ? AND client_id = ?",
            (project_id, client_id),
        ).fetchone()
        if not proj:
            raise ValueError(f"Project {project_id} not found for client {client_id}")

    cur = conn.execute(
        "INSERT INTO time_entry "
        "(entry_date, consultant_id, client_id, project_id, "
        " hours, details, billable) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            entry_date.isoformat(),
            consultant_id,
            client_id,
            project_id,
            hours,
            details,
            1 if billable else 0,
        ),
    )
    conn.commit()

    row = conn.execute(
        "SELECT te.*, c.name AS client_name "
        "FROM time_entry te JOIN client c ON te.client_id = c.id "
        "WHERE te.id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def update_time_entry(
    conn: sqlite3.Connection,
    entry_id: int,
    **fields,
) -> dict:
    """Update a time entry. Rejects if already invoiced.

    Accepted fields: entry_date, client_id, project_id, hours, details,
    billable.
    """
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM time_entry WHERE id = ?", (entry_id,)).fetchone()
    if not existing:
        raise ValueError(f"Time entry {entry_id} not found")
    if existing["invoice_id"]:
        raise ValueError(f"Time entry {entry_id} is invoiced — cannot edit")

    allowed = {"entry_date", "client_id", "project_id", "hours", "details", "billable"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        raise ValueError("No valid fields to update")

    # Convert types
    if "entry_date" in updates and isinstance(updates["entry_date"], date):
        updates["entry_date"] = updates["entry_date"].isoformat()
    if "billable" in updates:
        updates["billable"] = 1 if updates["billable"] else 0

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [entry_id]

    conn.execute(
        f"UPDATE time_entry SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
        params,
    )
    conn.commit()

    row = conn.execute(
        "SELECT te.*, c.name AS client_name "
        "FROM time_entry te JOIN client c ON te.client_id = c.id "
        "WHERE te.id = ?",
        (entry_id,),
    ).fetchone()
    return dict(row)


def delete_time_entry(
    conn: sqlite3.Connection,
    entry_id: int,
) -> None:
    """Delete a time entry. Rejects if invoiced."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id, invoice_id FROM time_entry WHERE id = ?", (entry_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Time entry {entry_id} not found")
    if existing["invoice_id"]:
        raise ValueError(f"Time entry {entry_id} is invoiced — cannot delete")

    conn.execute("DELETE FROM time_entry WHERE id = ?", (entry_id,))
    conn.commit()


def write_off_time_entry(
    conn: sqlite3.Connection,
    entry_id: int,
) -> dict:
    """Mark an uninvoiced time entry as written off."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id, invoice_id, is_written_off FROM time_entry WHERE id = ?",
        (entry_id,),
    ).fetchone()
    if not existing:
        raise ValueError(f"Time entry {entry_id} not found")
    if existing["invoice_id"]:
        raise ValueError(f"Time entry {entry_id} is invoiced — cannot write off")
    if existing["is_written_off"]:
        raise ValueError(f"Time entry {entry_id} is already written off")

    conn.execute(
        "UPDATE time_entry SET is_written_off = 1, updated_at = datetime('now') WHERE id = ?",
        (entry_id,),
    )
    conn.commit()

    row = conn.execute(
        "SELECT te.*, c.name AS client_name "
        "FROM time_entry te JOIN client c ON te.client_id = c.id "
        "WHERE te.id = ?",
        (entry_id,),
    ).fetchone()
    return dict(row)


def undo_write_off_time_entry(
    conn: sqlite3.Connection,
    entry_id: int,
) -> dict:
    """Reverse a write-off, making the entry unbilled again."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id, is_written_off FROM time_entry WHERE id = ?",
        (entry_id,),
    ).fetchone()
    if not existing:
        raise ValueError(f"Time entry {entry_id} not found")
    if not existing["is_written_off"]:
        raise ValueError(f"Time entry {entry_id} is not written off")

    conn.execute(
        "UPDATE time_entry SET is_written_off = 0, updated_at = datetime('now') WHERE id = ?",
        (entry_id,),
    )
    conn.commit()

    row = conn.execute(
        "SELECT te.*, c.name AS client_name "
        "FROM time_entry te JOIN client c ON te.client_id = c.id "
        "WHERE te.id = ?",
        (entry_id,),
    ).fetchone()
    return dict(row)


def _weekdays_between(start: date, end: date) -> int:
    """Count Mon-Fri days in [start, end] inclusive."""
    if start > end:
        return 0
    count = 0
    d = start
    while d <= end:
        if d.weekday() < 5:
            count += 1
        d += timedelta(days=1)
    return count


def get_unbilled_summary(
    conn: sqlite3.Connection,
    *,
    client_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Summary of unbilled (billable, not written-off, not invoiced) time.

    Returns per-client breakdowns and aggregate totals including
    avg_hours_per_weekday — weekdays between first entry date and
    today (or end filter), so weekend work raises the average.
    """
    _ensure_row_factory(conn)
    conditions = [
        "te.invoice_id IS NULL",
        "te.billable = 1",
        "te.is_written_off = 0",
    ]
    params: list = []

    if client_id:
        conditions.append("te.client_id = ?")
        params.append(client_id)
    if start:
        conditions.append("te.entry_date >= ?")
        params.append(start.isoformat())
    if end:
        conditions.append("te.entry_date <= ?")
        params.append(end.isoformat())

    where = "WHERE " + " AND ".join(conditions)

    rows = conn.execute(
        "SELECT c.id AS client_id, c.name AS client_name, "
        "  ROUND(COALESCE(SUM(te.hours), 0), 2) AS total_hours, "
        "  ROUND(COALESCE(SUM(te.hours * r.hourly_rate), 0), 2) AS total_dollars, "
        "  MIN(te.entry_date) AS first_date, "
        "  MAX(te.entry_date) AS last_date "
        "FROM time_entry te "
        "JOIN client c ON te.client_id = c.id "
        "JOIN rate r ON r.client_id = te.client_id "
        f"{where} "
        "GROUP BY c.id HAVING SUM(te.hours) > 0 "
        "ORDER BY total_dollars DESC",
        params,
    ).fetchall()

    clients = [dict(r) for r in rows]

    # Compute per-client avg_hours_per_weekday
    cap = end or date.today()
    for c in clients:
        first = date.fromisoformat(c["first_date"])
        weekdays = _weekdays_between(first, cap)
        c["weekday_count"] = weekdays
        c["avg_hours_per_weekday"] = round(c["total_hours"] / weekdays, 2) if weekdays else 0

    # Aggregate totals
    total_hours = sum(c["total_hours"] for c in clients)
    total_dollars = sum(c["total_dollars"] for c in clients)
    first_date = min((c["first_date"] for c in clients), default=None)
    weekday_count = _weekdays_between(date.fromisoformat(first_date), cap) if first_date else 0
    avg_hours_per_weekday = round(total_hours / weekday_count, 2) if weekday_count else 0

    return {
        "clients": clients,
        "total_hours": total_hours,
        "total_dollars": total_dollars,
        "first_date": first_date,
        "weekday_count": weekday_count,
        "avg_hours_per_weekday": avg_hours_per_weekday,
    }
