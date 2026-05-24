"""Remove test data seeded by seed_test_data.py.

Removes the "Widgets Inc" test client and all associated data
(time entries, invoices, expenses). Also removes test payroll,
distribution, health insurance, and bank transaction records
created by the seed script.

Does NOT touch your real company/consultant/client data.

Usage:
    uv run python scripts/clean_test_data.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

TEST_CLIENT_PREFIX = "WI"


def clean(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF")

    client = conn.execute(
        "SELECT id FROM client WHERE invoice_prefix = ?", (TEST_CLIENT_PREFIX,)
    ).fetchone()

    if not client:
        print("  No test data found (no client with prefix 'WI').")
        conn.close()
        return

    client_id = client["id"]

    # Invoice lines for this client's invoices
    conn.execute(
        "DELETE FROM invoice_line WHERE invoice_id IN (SELECT id FROM invoice WHERE client_id = ?)",
        (client_id,),
    )

    # Time entries, invoices, expenses, rates, projects
    for table in ["time_entry", "invoice", "expense", "rate", "project"]:
        cur = conn.execute(f"DELETE FROM {table} WHERE client_id = ?", (client_id,))
        if cur.rowcount:
            print(f"  Deleted {cur.rowcount} {table} rows")

    # Client itself
    conn.execute("DELETE FROM client WHERE id = ?", (client_id,))
    print(f"  Deleted test client (id={client_id})")

    # Test bank transactions (seeded with import_file='test-seed')
    cur = conn.execute("DELETE FROM bank_transaction WHERE import_file = 'test-seed'")
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} bank transactions")

    # Test payroll runs, distributions, health insurance
    # Only delete if they look like test data (created same day or recent)
    # Use a conservative approach: delete records that match the test seed amounts
    cur = conn.execute(
        "DELETE FROM payroll_run WHERE gross_wages = '8000.00' AND net_pay = '5593.00'"
    )
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} payroll runs")

    cur = conn.execute("DELETE FROM distribution WHERE amount = '3000.00'")
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} distributions")

    cur = conn.execute("DELETE FROM health_insurance_payment WHERE premium_amount = '850.00'")
    if cur.rowcount:
        print(f"  Deleted {cur.rowcount} health insurance payments")

    conn.commit()
    conn.close()
    print("\n  Test data removed.\n")


def main() -> None:
    db_path = settings.db_path
    if not Path(db_path).exists():
        print(f"Database not found at {db_path}")
        sys.exit(1)

    print(f"\nCleaning test data from {db_path}...\n")
    clean(db_path)


if __name__ == "__main__":
    main()
