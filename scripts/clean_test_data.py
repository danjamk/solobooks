"""Remove all demo data seeded by seed_test_data.py.

Finds every record tagged with '[demo]' (in notes fields) or 'demo'
(in import_file) and deletes it. Also removes demo clients and all
their linked data (time entries, invoices, invoice lines, expenses,
rates, projects).

Does NOT touch company or consultant rows — those may have been
created by the user before seeding.

Usage:
    uv run python scripts/clean_test_data.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

DEMO_TAG = "[demo]"
DEMO_IMPORT = "demo"


def clean(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF")

    total_deleted = 0

    # --- Bank transactions (tagged by import_file) ---
    cur = conn.execute("DELETE FROM bank_transaction WHERE import_file = ?", (DEMO_IMPORT,))
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} bank transactions")
        total_deleted += cur.rowcount

    # --- Tagged records in standalone tables ---
    for table in [
        "payroll_run",
        "distribution",
        "health_insurance_payment",
        "estimated_tax_payment",
    ]:
        cur = conn.execute(f"DELETE FROM {table} WHERE notes LIKE ?", (f"%{DEMO_TAG}%",))
        if cur.rowcount:
            print(f"  Deleted {cur.rowcount} {table} rows")
            total_deleted += cur.rowcount

    # --- Expenses (tagged by notes) ---
    cur = conn.execute("DELETE FROM expense WHERE notes LIKE ?", (f"%{DEMO_TAG}%",))
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} expense rows")
        total_deleted += cur.rowcount

    # --- Demo clients and all linked data ---
    demo_clients = conn.execute(
        "SELECT id, name FROM client WHERE name LIKE ?", (f"%{DEMO_TAG}%",)
    ).fetchall()

    for client in demo_clients:
        cid = client["id"]

        # Invoice lines for this client's invoices
        cur = conn.execute(
            "DELETE FROM invoice_line WHERE invoice_id IN "
            "(SELECT id FROM invoice WHERE client_id = ?)",
            (cid,),
        )
        if cur.rowcount:
            total_deleted += cur.rowcount

        # Client-linked tables
        for table in ["time_entry", "invoice", "rate", "project"]:
            cur = conn.execute(f"DELETE FROM {table} WHERE client_id = ?", (cid,))
            if cur.rowcount:
                print(f"  Deleted {cur.rowcount} {table} rows for {client['name']}")
                total_deleted += cur.rowcount

        conn.execute("DELETE FROM client WHERE id = ?", (cid,))
        print(f"  Deleted client: {client['name']}")
        total_deleted += 1

    # --- Catch any remaining tagged invoices (notes_to_client) ---
    orphan_invoices = conn.execute(
        "SELECT id FROM invoice WHERE notes_to_client LIKE ?", (f"%{DEMO_TAG}%",)
    ).fetchall()
    if orphan_invoices:
        ids = [r["id"] for r in orphan_invoices]
        ph = ",".join("?" * len(ids))
        conn.execute(f"DELETE FROM invoice_line WHERE invoice_id IN ({ph})", ids)
        conn.execute(
            f"UPDATE time_entry SET invoice_id = NULL WHERE invoice_id IN ({ph})",
            ids,
        )
        cur = conn.execute(f"DELETE FROM invoice WHERE id IN ({ph})", ids)
        if cur.rowcount:
            print(f"  Deleted {cur.rowcount} orphan demo invoices")
            total_deleted += cur.rowcount

    conn.commit()
    conn.close()

    if total_deleted:
        print(f"\n  Removed {total_deleted} demo records.\n")
    else:
        print("  No demo data found.\n")


def main() -> None:
    db_path = settings.db_path
    if not Path(db_path).exists():
        print(f"Database not found at {db_path}")
        sys.exit(1)

    print(f"\nCleaning demo data from {db_path}...\n")
    clean(db_path)


if __name__ == "__main__":
    main()
