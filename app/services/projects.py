"""Project service — CRUD for project rows.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def list_projects(
    conn: sqlite3.Connection,
    *,
    client_id: int | None = None,
    active_only: bool = True,
) -> list[dict]:
    """List projects with optional client filter."""
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if active_only:
        conditions.append("p.active = 1")
    if client_id:
        conditions.append("p.client_id = ?")
        params.append(client_id)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        "SELECT p.*, c.name AS client_name "
        "FROM project p "
        "JOIN client c ON p.client_id = c.id "
        f"{where} "
        "ORDER BY c.name, p.name",
        params,
    ).fetchall()

    return [dict(r) for r in rows]


def create_project(
    conn: sqlite3.Connection,
    client_id: int,
    name: str,
    billing_type: str = "T_AND_M",
    *,
    quoted_amount: str | None = None,
) -> dict:
    """Create a project. Returns the new row as a dict."""
    _ensure_row_factory(conn)

    client = conn.execute("SELECT id FROM client WHERE id = ?", (client_id,)).fetchone()
    if not client:
        raise ValueError(f"Client {client_id} not found")

    if billing_type not in ("T_AND_M", "FIXED_BID"):
        raise ValueError(f"Invalid billing_type '{billing_type}' — must be T_AND_M or FIXED_BID")

    cur = conn.execute(
        "INSERT INTO project (client_id, name, billing_type, quoted_amount) VALUES (?, ?, ?, ?)",
        (client_id, name, billing_type, quoted_amount),
    )
    conn.commit()

    row = conn.execute(
        "SELECT p.*, c.name AS client_name "
        "FROM project p JOIN client c ON p.client_id = c.id "
        "WHERE p.id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def update_project(
    conn: sqlite3.Connection,
    project_id: int,
    **fields,
) -> dict:
    """Update a project.

    Accepted fields: name, billing_type, quoted_amount, active.
    """
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
    if not existing:
        raise ValueError(f"Project {project_id} not found")

    allowed = {"name", "billing_type", "quoted_amount", "active"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        raise ValueError("No valid fields to update")

    if "billing_type" in updates and updates["billing_type"] not in ("T_AND_M", "FIXED_BID"):
        raise ValueError(
            f"Invalid billing_type '{updates['billing_type']}' — must be T_AND_M or FIXED_BID"
        )

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [project_id]

    conn.execute(
        f"UPDATE project SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
        params,
    )
    conn.commit()

    row = conn.execute(
        "SELECT p.*, c.name AS client_name "
        "FROM project p JOIN client c ON p.client_id = c.id "
        "WHERE p.id = ?",
        (project_id,),
    ).fetchone()
    return dict(row)
