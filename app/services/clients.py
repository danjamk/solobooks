"""Client service — CRUD for clients and rates.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def _default_consultant_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if not row:
        raise ValueError("No consultant found")
    return row["id"]


def list_clients(
    conn: sqlite3.Connection,
    *,
    active_only: bool = True,
) -> list[dict]:
    """List clients with their current hourly rate."""
    _ensure_row_factory(conn)
    active_filter = "WHERE c.active = 1" if active_only else ""
    rows = conn.execute(
        "SELECT c.*, "
        "  (SELECT hourly_rate FROM rate "
        "   WHERE client_id = c.id ORDER BY effective_from DESC LIMIT 1"
        "  ) AS hourly_rate "
        f"FROM client c {active_filter} ORDER BY c.name"
    ).fetchall()
    return [dict(r) for r in rows]


def get_client_detail(
    conn: sqlite3.Connection,
    client_id: int,
) -> dict:
    """Full client detail including rate history."""
    _ensure_row_factory(conn)
    client = conn.execute("SELECT * FROM client WHERE id = ?", (client_id,)).fetchone()
    if not client:
        raise ValueError(f"Client {client_id} not found")

    rate_history = conn.execute(
        "SELECT hourly_rate, effective_from FROM rate "
        "WHERE client_id = ? ORDER BY effective_from DESC",
        (client_id,),
    ).fetchall()

    result = dict(client)
    result["rate_history"] = [dict(r) for r in rate_history]
    result["current_rate"] = str(rate_history[0]["hourly_rate"]) if rate_history else None
    return result


def create_client(
    conn: sqlite3.Connection,
    name: str,
    invoice_prefix: str,
    *,
    bill_to_address: str | None = None,
    bill_to_emails: str | None = None,
    default_terms: str = "Net 30",
    payment_method: str | None = None,
    payment_instructions: str | None = None,
    cadence: str | None = None,
    pdf_filename_prefix: str | None = None,
    hourly_rate: str | None = None,
) -> dict:
    """Create a client. Optionally sets initial hourly rate."""
    _ensure_row_factory(conn)

    cur = conn.execute(
        "INSERT INTO client "
        "(name, invoice_prefix, bill_to_address, bill_to_emails, "
        " default_terms, payment_method, payment_instructions, cadence, "
        " pdf_filename_prefix) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            invoice_prefix,
            bill_to_address,
            bill_to_emails,
            default_terms,
            payment_method,
            payment_instructions,
            cadence,
            pdf_filename_prefix,
        ),
    )
    client_id = cur.lastrowid

    if hourly_rate:
        consultant_id = _default_consultant_id(conn)
        conn.execute(
            "INSERT INTO rate (client_id, consultant_id, "
            "effective_from, hourly_rate) VALUES (?, ?, ?, ?)",
            (client_id, consultant_id, date.today().isoformat(), hourly_rate),
        )

    conn.commit()

    return get_client_detail(conn, client_id)


def update_client(
    conn: sqlite3.Connection,
    client_id: int,
    **fields,
) -> dict:
    """Update a client. Handles rate changes by inserting new rate rows.

    Accepted fields: name, invoice_prefix, bill_to_address,
    bill_to_emails, default_terms, payment_method,
    payment_instructions, cadence, active, hourly_rate.
    """
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM client WHERE id = ?", (client_id,)).fetchone()
    if not existing:
        raise ValueError(f"Client {client_id} not found")

    # Handle rate separately
    new_rate = fields.pop("hourly_rate", None)

    allowed = {
        "name",
        "invoice_prefix",
        "bill_to_address",
        "bill_to_emails",
        "default_terms",
        "payment_method",
        "payment_instructions",
        "cadence",
        "pdf_filename_prefix",
        "active",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}

    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [client_id]
        conn.execute(
            f"UPDATE client SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            params,
        )

    if new_rate is not None:
        current = conn.execute(
            "SELECT hourly_rate FROM rate WHERE client_id = ? ORDER BY effective_from DESC LIMIT 1",
            (client_id,),
        ).fetchone()
        new_decimal = Decimal(str(new_rate))
        if not current or Decimal(str(current["hourly_rate"])) != new_decimal:
            consultant_id = _default_consultant_id(conn)
            conn.execute(
                "INSERT INTO rate (client_id, consultant_id, "
                "effective_from, hourly_rate) VALUES (?, ?, ?, ?)",
                (client_id, consultant_id, date.today().isoformat(), str(new_decimal)),
            )

    conn.commit()
    return get_client_detail(conn, client_id)
