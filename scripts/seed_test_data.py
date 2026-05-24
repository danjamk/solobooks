"""Seed the database with a realistic test scenario.

Creates a test client ("Widgets Inc") with time entries, invoices,
expenses, a payroll run, and bank transactions — enough data to
exercise every feature in the UI.

Safe to run on an existing DB. Uses a dedicated client prefix ("WI")
so it won't collide with real data. Run clean_test_data.py to remove.

Usage:
    uv run python scripts/seed_test_data.py
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

TEST_CLIENT_PREFIX = "WI"
TEST_CLIENT_NAME = "Widgets Inc"


def seed(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    # Check for existing test data
    existing = conn.execute(
        "SELECT id FROM client WHERE invoice_prefix = ?", (TEST_CLIENT_PREFIX,)
    ).fetchone()
    if existing:
        print(f"  Test client '{TEST_CLIENT_NAME}' already exists (id={existing['id']}). Skipping.")
        print("  Run clean_test_data.py first if you want to re-seed.")
        conn.close()
        return

    # Ensure company and consultant exist
    company = conn.execute("SELECT id FROM company LIMIT 1").fetchone()
    if not company:
        conn.execute(
            "INSERT INTO company (name, display_name, email) "
            "VALUES ('Test Company LLC', 'Test Company', 'hello@example.com')"
        )
        print("  Created test company")

    consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if not consultant:
        conn.execute(
            "INSERT INTO consultant (name, email) VALUES ('Test Consultant', 'test@example.com')"
        )
        print("  Created test consultant")

    consultant_id = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()["id"]

    # --- Client + Rate ---
    conn.execute(
        "INSERT INTO client (name, invoice_prefix, default_terms, payment_method, "
        "bill_to_address, bill_to_emails, cadence) "
        "VALUES (?, ?, 'Net 30', 'ACH', '100 Widget Way\nTestville, CA 90210', "
        "'billing@widgets.example.com', 'biweekly')",
        (TEST_CLIENT_NAME, TEST_CLIENT_PREFIX),
    )
    client_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (?, ?, '2025-01-01', '175.00')",
        (client_id, consultant_id),
    )
    print(f"  Created client: {TEST_CLIENT_NAME} (${175}/hr)")

    # --- Project ---
    conn.execute(
        "INSERT INTO project (client_id, name, billing_type) "
        "VALUES (?, 'Platform Rebuild', 'T_AND_M')",
        (client_id,),
    )
    project_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    # --- Time entries: 3 weeks of work ---
    today = date.today()
    time_entries = []
    descriptions = [
        "Architecture review and planning",
        "API endpoint implementation",
        "Database schema migration",
        "Frontend component work",
        "Code review and testing",
        "Bug fixes and polish",
        "Client sync meeting",
        "Documentation updates",
        "Performance optimization",
        "Deploy and monitoring setup",
    ]

    # Week 1-2: already invoiced (will create invoice below)
    invoice_start = today - timedelta(days=28)
    invoice_end = today - timedelta(days=15)
    d = invoice_start
    entry_idx = 0
    while d <= invoice_end:
        if d.weekday() < 5:  # weekdays only
            hours = 6.5 if d.weekday() < 3 else 4.0
            conn.execute(
                "INSERT INTO time_entry (entry_date, consultant_id, client_id, project_id, "
                "hours, details, billable) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    d.isoformat(),
                    consultant_id,
                    client_id,
                    project_id,
                    str(hours),
                    descriptions[entry_idx % len(descriptions)],
                ),
            )
            time_entries.append(d)
            entry_idx += 1
        d += timedelta(days=1)

    # Week 3-now: unbilled (current work)
    unbilled_start = today - timedelta(days=14)
    d = unbilled_start
    while d <= today:
        if d.weekday() < 5:
            hours = 7.0 if d.weekday() < 2 else 5.5
            conn.execute(
                "INSERT INTO time_entry (entry_date, consultant_id, client_id, project_id, "
                "hours, details, billable) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    d.isoformat(),
                    consultant_id,
                    client_id,
                    project_id,
                    str(hours),
                    descriptions[entry_idx % len(descriptions)],
                ),
            )
            entry_idx += 1
        d += timedelta(days=1)

    # One non-billable entry
    conn.execute(
        "INSERT INTO time_entry (entry_date, consultant_id, client_id, project_id, "
        "hours, details, billable) VALUES (?, ?, ?, ?, '1.0', 'Internal tooling', 0)",
        (today.isoformat(), consultant_id, client_id, project_id),
    )

    print(f"  Created {entry_idx + 1} time entries")

    # --- Invoice for weeks 1-2 ---
    invoiced_entries = conn.execute(
        "SELECT id, hours FROM time_entry WHERE client_id = ? AND billable = 1 "
        "AND entry_date >= ? AND entry_date <= ?",
        (client_id, invoice_start.isoformat(), invoice_end.isoformat()),
    ).fetchall()

    total_hours = sum(float(e["hours"]) for e in invoiced_entries)
    total_amount = total_hours * 175.0
    inv_number = f"{TEST_CLIENT_PREFIX}-{invoice_end.isoformat()}"

    conn.execute(
        "INSERT INTO invoice (invoice_number, client_id, consultant_id, billing_mode, "
        "invoice_date, period_start, period_end, total, status) "
        "VALUES (?, ?, ?, 'T_AND_M', ?, ?, ?, ?, 'SUBMITTED')",
        (
            inv_number,
            client_id,
            consultant_id,
            invoice_end.isoformat(),
            invoice_start.isoformat(),
            invoice_end.isoformat(),
            str(total_amount),
        ),
    )
    invoice_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    # Link time entries to invoice
    entry_ids = [e["id"] for e in invoiced_entries]
    for eid in entry_ids:
        conn.execute("UPDATE time_entry SET invoice_id = ? WHERE id = ?", (invoice_id, eid))

    # Invoice lines
    for order, entry in enumerate(invoiced_entries):
        amount = float(entry["hours"]) * 175.0
        conn.execute(
            "INSERT INTO invoice_line (invoice_id, line_type, line_date, description, "
            "quantity, unit_rate, amount, source_time_entry_id, display_order) "
            "VALUES (?, 'TIME', ?, 'Consulting', ?, '175.00', ?, ?, ?)",
            (
                invoice_id,
                invoice_start.isoformat(),
                str(entry["hours"]),
                str(amount),
                entry["id"],
                order,
            ),
        )

    print(f"  Created invoice: {inv_number} ({total_hours}h, ${total_amount:,.2f})")

    # --- Expenses ---
    expenses = [
        (today - timedelta(days=20), "GitHub", "software", "14.00", "BUSINESS"),
        (today - timedelta(days=18), "Claude Pro", "software", "20.00", "BUSINESS"),
        (today - timedelta(days=10), "Office supplies", "office", "47.50", "PERSONAL"),
        (today - timedelta(days=5), "Client lunch", "meals", "62.30", "PERSONAL"),
        (today - timedelta(days=2), "AWS hosting", "hosting", "156.00", "BUSINESS"),
    ]
    for exp_date, vendor, category, amount, source in expenses:
        conn.execute(
            "INSERT INTO expense (incurred_date, consultant_id, vendor, category, "
            "amount, payment_source) VALUES (?, ?, ?, ?, ?, ?)",
            (exp_date.isoformat(), consultant_id, vendor, category, amount, source),
        )
    print(f"  Created {len(expenses)} expenses (2 personal, 3 business)")

    # --- Payroll run ---
    pay_date = today - timedelta(days=7)
    conn.execute(
        "INSERT INTO payroll_run (pay_date, period_start, period_end, gross_wages, "
        "employee_fica, employer_fica, federal_withholding, state_withholding, "
        "net_pay, tax_year) VALUES (?, ?, ?, '8000.00', '612.00', '612.00', "
        "'1400.00', '395.00', '5593.00', ?)",
        (
            pay_date.isoformat(),
            (pay_date - timedelta(days=14)).isoformat(),
            (pay_date - timedelta(days=1)).isoformat(),
            today.year,
        ),
    )
    print("  Created payroll run")

    # --- Distribution ---
    conn.execute(
        "INSERT INTO distribution (distribution_date, amount, tax_year) VALUES (?, '3000.00', ?)",
        ((today - timedelta(days=3)).isoformat(), today.year),
    )
    print("  Created distribution ($3,000)")

    # --- Health insurance payment ---
    coverage_month = f"{today.year}-{today.month:02d}"
    conn.execute(
        "INSERT INTO health_insurance_payment (coverage_month, premium_amount, tax_year) "
        "VALUES (?, '850.00', ?)",
        (coverage_month, today.year),
    )
    print(f"  Created health insurance payment ({coverage_month})")

    # --- Bank transactions ---
    bank_txns = [
        (today - timedelta(days=25), 2850.00, "Zelle payment from Widgets Inc", "ACH_CREDIT"),
        (today - timedelta(days=20), -14.00, "GITHUB SUBSCRIPTION", "DEBIT_CARD"),
        (today - timedelta(days=18), -20.00, "CLAUDE.AI SUBSCRIPTION", "DEBIT_CARD"),
        (today - timedelta(days=7), -5593.00, "PAYCHEX CO ENTRY DESCR:NET", "MISC_DEBIT"),
        (today - timedelta(days=7), -2007.00, "PAYCHEX CO ENTRY DESCR:TAX", "MISC_DEBIT"),
        (today - timedelta(days=3), -3000.00, "Online Transfer to CHK ...1234", "ACCT_XFER"),
        (today - timedelta(days=2), -156.00, "AMAZON WEB SERVICES", "DEBIT_CARD"),
    ]
    for txn_date, amount, desc, btype in bank_txns:
        import hashlib

        raw = f"{txn_date.isoformat()}|{amount}|{desc}"
        h = hashlib.sha256(raw.encode()).hexdigest()[:16]

        # Auto-categorize
        from app.services.banking import _suggest_category

        suggestion = _suggest_category(desc)
        suggested_cat = suggestion[0] if suggestion else None

        conn.execute(
            "INSERT OR IGNORE INTO bank_transaction (posted_date, amount, description, "
            "bank_type, tax_year, import_hash, suggested_category, import_file) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'test-seed')",
            (txn_date.isoformat(), str(amount), desc, btype, today.year, h, suggested_cat),
        )
    print(f"  Created {len(bank_txns)} bank transactions")

    conn.commit()
    conn.close()

    print("\n  Test data ready. Start the app with: make run")
    print("  Remove test data with: make clean-test-data\n")


def main() -> None:
    db_path = settings.db_path
    if not Path(db_path).exists():
        print(f"Database not found at {db_path}")
        print("Run: make provision  (or make provision-sample)")
        sys.exit(1)

    print(f"\nSeeding test data into {db_path}...\n")
    seed(db_path)


if __name__ == "__main__":
    main()
