"""Bootstrap solobooks with sample or user-provided data.

Usage:
    uv run python scripts/bootstrap.py              # interactive setup
    uv run python scripts/bootstrap.py --sample      # load sample data (no prompts)

Runs migrations first, then creates company, consultant, and a sample
client. Safe to run on an existing DB — skips anything that already exists.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402


def _run_migrations(db_path: str) -> None:
    """Apply all pending migrations."""
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")

    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migration "
        "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )

    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migration").fetchall()}

    for sql_file in sorted(migrations_dir.glob("*.sql")):
        version = sql_file.stem
        if version in applied:
            continue
        print(f"  Applying {sql_file.name}...")
        conn.executescript(sql_file.read_text())
        conn.execute("INSERT INTO schema_migration (version) VALUES (?)", (version,))
        conn.commit()

    conn.close()


def _prompt(label: str, default: str = "") -> str:
    """Prompt for input with an optional default."""
    suffix = f" [{default}]" if default else ""
    value = input(f"  {label}{suffix}: ").strip()
    return value or default


def _has_rows(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0


def bootstrap_sample(db_path: str) -> None:
    """Load sample data — no prompts."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    if not _has_rows(conn, "company"):
        conn.execute(
            "INSERT INTO company (name, display_name, email) "
            "VALUES ('My Consulting LLC', 'My Consulting', 'hello@example.com')"
        )
        print("  Created sample company: My Consulting LLC")

    if not _has_rows(conn, "consultant"):
        conn.execute(
            "INSERT INTO consultant (name, email) "
            "VALUES ('The Consultant', 'consultant@example.com')"
        )
        print("  Created sample consultant: The Consultant")

    if not _has_rows(conn, "client"):
        conn.execute(
            "INSERT INTO client (name, invoice_prefix, default_terms, payment_method) "
            "VALUES ('Sample Client', 'SC', 'Net 30', 'ACH')"
        )
        consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
        client = conn.execute("SELECT id FROM client LIMIT 1").fetchone()
        conn.execute(
            "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
            "VALUES (?, ?, date('now'), '150.00')",
            (client["id"], consultant["id"]),
        )
        print("  Created sample client: Sample Client ($150/hr)")

    conn.commit()
    conn.close()


def bootstrap_interactive(db_path: str) -> None:
    """Walk the user through setup."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # --- Company ---
    if _has_rows(conn, "company"):
        company = conn.execute("SELECT name FROM company LIMIT 1").fetchone()
        print(f"\n  Company already exists: {company['name']}")
    else:
        print("\n  --- Company Setup ---")
        name = _prompt("Company name", "My Consulting LLC")
        display = _prompt("Display name (for invoices)", name)
        email = _prompt("Email", "")
        phone = _prompt("Phone", "")
        address = _prompt("Address (one line or empty)", "")

        conn.execute(
            "INSERT INTO company (name, display_name, email, phone, address) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, display, email or None, phone or None, address or None),
        )
        print(f"  Created company: {name}")

    # --- Consultant ---
    if _has_rows(conn, "consultant"):
        consultant = conn.execute("SELECT name FROM consultant LIMIT 1").fetchone()
        print(f"  Consultant already exists: {consultant['name']}")
    else:
        print("\n  --- Consultant Setup ---")
        name = _prompt("Your name")
        email = _prompt("Email")
        phone = _prompt("Phone", "")

        conn.execute(
            "INSERT INTO consultant (name, email, phone) VALUES (?, ?, ?)",
            (name, email, phone or None),
        )
        print(f"  Created consultant: {name}")

    # --- Client ---
    if _has_rows(conn, "client"):
        count = conn.execute("SELECT COUNT(*) FROM client").fetchone()[0]
        print(f"  {count} client(s) already exist")
    else:
        print("\n  --- First Client ---")
        create_client = _prompt("Add a client now? (y/n)", "y")
        if create_client.lower() == "y":
            client_name = _prompt("Client name")
            prefix = _prompt("Invoice prefix (2-4 chars)", client_name[:2].upper())
            rate = _prompt("Hourly rate", "150")

            conn.execute(
                "INSERT INTO client (name, invoice_prefix, default_terms) VALUES (?, ?, 'Net 30')",
                (client_name, prefix),
            )
            client_id = conn.execute("SELECT id FROM client ORDER BY id DESC LIMIT 1").fetchone()[
                "id"
            ]
            consultant_id = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()["id"]
            conn.execute(
                "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
                "VALUES (?, ?, date('now'), ?)",
                (client_id, consultant_id, rate),
            )
            print(f"  Created client: {client_name} (${rate}/hr)")

    conn.commit()
    conn.close()


def main() -> None:
    sample_mode = "--sample" in sys.argv

    db_path = settings.db_path
    db_dir = Path(db_path).parent
    db_dir.mkdir(parents=True, exist_ok=True)

    print(f"\nsolobooks bootstrap ({settings.env})")
    print(f"  DB: {db_path}\n")

    print("Running migrations...")
    _run_migrations(db_path)
    print()

    if sample_mode:
        print("Loading sample data...")
        bootstrap_sample(db_path)
    else:
        bootstrap_interactive(db_path)

    port = settings.web_port
    print("\nDone! Start the app with: make run")
    print(f"  Web UI: http://localhost:{port}\n")


if __name__ == "__main__":
    main()
