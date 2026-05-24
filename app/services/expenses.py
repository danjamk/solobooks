"""Expense service — CRUD for expense rows.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3
from datetime import date

EXPENSE_CATEGORIES = [
    "advertising",
    "office_supplies",
    "software",
    "hosting",
    "professional_services",
    "insurance",
    "travel",
    "meals",
    "education",
    "equipment",
    "phone_internet",
    "dues_subscriptions",
    "bank_fees",
    "taxes_licenses",
    "other",
]

PAYMENT_SOURCES = ["BUSINESS", "PERSONAL"]


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def _default_consultant_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if not row:
        raise ValueError("No consultant found")
    return row["id"]


def list_expenses(
    conn: sqlite3.Connection,
    *,
    client_id: int | None = None,
    start: date | None = None,
    end: date | None = None,
    billable: str = "all",  # "yes" | "no" | "all"
    payment_source: str = "all",  # "BUSINESS" | "PERSONAL" | "all"
    category: str | None = None,
) -> list[dict]:
    """List expenses with optional filters."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if client_id:
        conditions.append("e.client_id = ?")
        params.append(client_id)
    if start:
        conditions.append("e.incurred_date >= ?")
        params.append(start.isoformat())
    if end:
        conditions.append("e.incurred_date <= ?")
        params.append(end.isoformat())
    if billable == "yes":
        conditions.append("e.billable = 1")
    elif billable == "no":
        conditions.append("e.billable = 0")
    if payment_source in PAYMENT_SOURCES:
        conditions.append("e.payment_source = ?")
        params.append(payment_source)
    if category:
        conditions.append("e.category = ?")
        params.append(category)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        "SELECT e.*, c.name AS client_name, "
        "  p.name AS project_name, "
        "  i.invoice_number "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        "LEFT JOIN project p ON e.project_id = p.id "
        "LEFT JOIN invoice i ON e.invoice_id = i.id "
        f"{where} "
        "ORDER BY e.incurred_date DESC, e.id DESC",
        params,
    ).fetchall()

    return [dict(r) for r in rows]


def create_expense(
    conn: sqlite3.Connection,
    incurred_date: date,
    amount: str,
    *,
    consultant_id: int | None = None,
    client_id: int | None = None,
    project_id: int | None = None,
    vendor: str | None = None,
    category: str | None = None,
    billable: bool = False,
    payment_source: str = "BUSINESS",
    notes: str | None = None,
) -> dict:
    """Create an expense. Returns the new row as a dict."""
    _ensure_row_factory(conn)
    if consultant_id is None:
        consultant_id = _default_consultant_id(conn)

    if payment_source not in PAYMENT_SOURCES:
        raise ValueError(
            f"Invalid payment_source '{payment_source}' — must be one of {PAYMENT_SOURCES}"
        )

    if client_id:
        client = conn.execute("SELECT id FROM client WHERE id = ?", (client_id,)).fetchone()
        if not client:
            raise ValueError(f"Client {client_id} not found")

    if project_id:
        proj = conn.execute("SELECT id FROM project WHERE id = ?", (project_id,)).fetchone()
        if not proj:
            raise ValueError(f"Project {project_id} not found")

    cur = conn.execute(
        "INSERT INTO expense "
        "(incurred_date, consultant_id, client_id, project_id, "
        " vendor, category, amount, billable, payment_source, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            incurred_date.isoformat(),
            consultant_id,
            client_id,
            project_id,
            vendor,
            category,
            amount,
            1 if billable else 0,
            payment_source,
            notes,
        ),
    )
    conn.commit()

    row = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        "WHERE e.id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def update_expense(
    conn: sqlite3.Connection,
    expense_id: int,
    **fields,
) -> dict:
    """Update an expense. Rejects if already invoiced.

    Accepted fields: incurred_date, client_id, project_id, vendor,
    category, amount, billable, payment_source, reimbursed_date, notes.
    """
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM expense WHERE id = ?", (expense_id,)).fetchone()
    if not existing:
        raise ValueError(f"Expense {expense_id} not found")
    if existing["invoice_id"]:
        raise ValueError(f"Expense {expense_id} is invoiced — cannot edit")

    allowed = {
        "incurred_date",
        "client_id",
        "project_id",
        "vendor",
        "category",
        "amount",
        "billable",
        "payment_source",
        "reimbursed_date",
        "notes",
    }
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        raise ValueError("No valid fields to update")

    if "payment_source" in updates and updates["payment_source"] not in PAYMENT_SOURCES:
        raise ValueError(
            f"Invalid payment_source '{updates['payment_source']}' — "
            f"must be one of {PAYMENT_SOURCES}"
        )

    if "incurred_date" in updates and isinstance(updates["incurred_date"], date):
        updates["incurred_date"] = updates["incurred_date"].isoformat()
    if "reimbursed_date" in updates and isinstance(updates["reimbursed_date"], date):
        updates["reimbursed_date"] = updates["reimbursed_date"].isoformat()
    if "billable" in updates:
        updates["billable"] = 1 if updates["billable"] else 0

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [expense_id]

    conn.execute(
        f"UPDATE expense SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
        params,
    )
    conn.commit()

    row = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        "WHERE e.id = ?",
        (expense_id,),
    ).fetchone()
    return dict(row)


def get_unreimbursed_expenses(
    conn: sqlite3.Connection,
    *,
    consultant_id: int | None = None,
) -> dict:
    """List PERSONAL expenses that have not been reimbursed."""
    _ensure_row_factory(conn)
    conditions = [
        "e.payment_source = 'PERSONAL'",
        "e.reimbursed_date IS NULL",
    ]
    params: list = []

    if consultant_id is not None:
        conditions.append("e.consultant_id = ?")
        params.append(consultant_id)

    where = "WHERE " + " AND ".join(conditions)

    rows = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        f"{where} "
        "ORDER BY e.incurred_date ASC, e.id ASC",
        params,
    ).fetchall()

    expenses = [dict(r) for r in rows]
    total = sum(float(e["amount"]) for e in expenses)

    return {
        "expenses": expenses,
        "total": round(total, 2),
        "count": len(expenses),
    }


def record_reimbursement(
    conn: sqlite3.Connection,
    expense_ids: list[int],
    reimbursed_date: date | None = None,
) -> dict:
    """Batch-mark PERSONAL expenses as reimbursed.

    Validates all IDs exist and are PERSONAL before updating any.
    Returns the updated expenses.
    """
    _ensure_row_factory(conn)
    if not expense_ids:
        raise ValueError("No expense IDs provided")

    rd = (reimbursed_date or date.today()).isoformat()

    # Validate all expenses first
    for eid in expense_ids:
        row = conn.execute(
            "SELECT id, payment_source, reimbursed_date FROM expense WHERE id = ?",
            (eid,),
        ).fetchone()
        if not row:
            raise ValueError(f"Expense {eid} not found")
        if row["payment_source"] != "PERSONAL":
            raise ValueError(f"Expense {eid} is BUSINESS — cannot reimburse")
        if row["reimbursed_date"]:
            raise ValueError(f"Expense {eid} already reimbursed on {row['reimbursed_date']}")

    # Update all
    for eid in expense_ids:
        conn.execute(
            "UPDATE expense SET reimbursed_date = ?, updated_at = datetime('now') WHERE id = ?",
            (rd, eid),
        )
    conn.commit()

    # Return updated rows
    placeholders = ",".join("?" for _ in expense_ids)
    rows = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        f"WHERE e.id IN ({placeholders}) "
        "ORDER BY e.incurred_date ASC",
        expense_ids,
    ).fetchall()

    expenses = [dict(r) for r in rows]
    total = sum(float(e["amount"]) for e in expenses)

    return {
        "expenses": expenses,
        "total_reimbursed": round(total, 2),
        "count": len(expenses),
        "reimbursed_date": rd,
    }


def mark_reimbursed(
    conn: sqlite3.Connection,
    expense_id: int,
    reimbursed_date: date | None = None,
) -> dict:
    """Set reimbursed_date on a PERSONAL expense."""
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM expense WHERE id = ?", (expense_id,)).fetchone()
    if not existing:
        raise ValueError(f"Expense {expense_id} not found")
    if existing["payment_source"] != "PERSONAL":
        raise ValueError(
            f"Expense {expense_id} is BUSINESS — only PERSONAL expenses can be reimbursed"
        )

    rd = (reimbursed_date or date.today()).isoformat()
    conn.execute(
        "UPDATE expense SET reimbursed_date = ?, updated_at = datetime('now') WHERE id = ?",
        (rd, expense_id),
    )
    conn.commit()

    row = conn.execute(
        "SELECT e.*, c.name AS client_name "
        "FROM expense e "
        "LEFT JOIN client c ON e.client_id = c.id "
        "WHERE e.id = ?",
        (expense_id,),
    ).fetchone()
    return dict(row)


def delete_expense(
    conn: sqlite3.Connection,
    expense_id: int,
) -> None:
    """Delete an expense. Rejects if invoiced."""
    _ensure_row_factory(conn)
    existing = conn.execute(
        "SELECT id, invoice_id FROM expense WHERE id = ?", (expense_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Expense {expense_id} not found")
    if existing["invoice_id"]:
        raise ValueError(f"Expense {expense_id} is invoiced — cannot delete")

    conn.execute("DELETE FROM expense WHERE id = ?", (expense_id,))
    conn.commit()
