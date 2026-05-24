"""Admin service — company and consultant CRUD.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import sqlite3


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def get_company(conn: sqlite3.Connection) -> dict | None:
    """Return the single company row, or None if not seeded."""
    _ensure_row_factory(conn)
    row = conn.execute("SELECT * FROM company LIMIT 1").fetchone()
    return dict(row) if row else None


def create_company(
    conn: sqlite3.Connection,
    name: str,
    **fields,
) -> dict:
    """Create the company row. Only one company is supported."""
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT id FROM company LIMIT 1").fetchone()
    if existing:
        raise ValueError("Company already exists — use update_company instead")

    allowed = {"display_name", "address", "phone", "email"}
    extras = {k: v for k, v in fields.items() if k in allowed and v}

    cols = ["name"] + list(extras.keys())
    vals = [name] + list(extras.values())
    placeholders = ", ".join("?" for _ in cols)
    col_names = ", ".join(cols)

    cur = conn.execute(
        f"INSERT INTO company ({col_names}) VALUES ({placeholders})",
        vals,
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM company WHERE id = ?", (cur.lastrowid,)).fetchone())


def update_company(
    conn: sqlite3.Connection,
    **fields,
) -> dict:
    """Update the single company row."""
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM company LIMIT 1").fetchone()
    if not existing:
        raise ValueError("No company row found — create one first via Settings")

    allowed = {"name", "display_name", "address", "phone", "email"}
    updates = {k: v for k, v in fields.items() if k in allowed}

    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [existing["id"]]
        conn.execute(
            f"UPDATE company SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            params,
        )
        conn.commit()

    return get_company(conn)


def get_consultant(conn: sqlite3.Connection, consultant_id: int) -> dict:
    """Return a single consultant."""
    _ensure_row_factory(conn)
    row = conn.execute("SELECT * FROM consultant WHERE id = ?", (consultant_id,)).fetchone()
    if not row:
        raise ValueError(f"Consultant {consultant_id} not found")
    return dict(row)


def get_default_consultant(conn: sqlite3.Connection) -> dict | None:
    """Return the first (default) consultant, or None."""
    _ensure_row_factory(conn)
    row = conn.execute("SELECT * FROM consultant LIMIT 1").fetchone()
    return dict(row) if row else None


def create_consultant(
    conn: sqlite3.Connection,
    name: str,
    email: str,
    **fields,
) -> dict:
    """Create a consultant."""
    _ensure_row_factory(conn)
    allowed = {"address", "phone"}
    extras = {k: v for k, v in fields.items() if k in allowed and v}

    cols = ["name", "email"] + list(extras.keys())
    vals = [name, email] + list(extras.values())
    placeholders = ", ".join("?" for _ in cols)
    col_names = ", ".join(cols)

    cur = conn.execute(
        f"INSERT INTO consultant ({col_names}) VALUES ({placeholders})",
        vals,
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM consultant WHERE id = ?", (cur.lastrowid,)).fetchone())


def update_consultant(
    conn: sqlite3.Connection,
    consultant_id: int,
    **fields,
) -> dict:
    """Update a consultant."""
    _ensure_row_factory(conn)
    existing = conn.execute("SELECT * FROM consultant WHERE id = ?", (consultant_id,)).fetchone()
    if not existing:
        raise ValueError(f"Consultant {consultant_id} not found")

    allowed = {"name", "email", "address", "phone", "active"}
    updates = {k: v for k, v in fields.items() if k in allowed}

    if updates:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [consultant_id]
        conn.execute(
            f"UPDATE consultant SET {set_clause}, updated_at = datetime('now') WHERE id = ?",
            params,
        )
        conn.commit()

    return get_consultant(conn, consultant_id)
