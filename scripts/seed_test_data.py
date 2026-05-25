"""Seed the database with a full-year demo scenario.

Creates two clients with 12 months of time entries, invoices, expenses,
payroll, S-Corp financials, and bank transactions. Produces a rich
dashboard suitable for screenshots and feature demos.

Every demo record is tagged (notes='[demo]' or import_file='demo') so
clean_test_data.py can remove it all reliably.

Safe to run on an existing DB — skips if demo data already exists.

Usage:
    uv run python scripts/seed_test_data.py
"""

from __future__ import annotations

import hashlib
import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.services.banking import _suggest_category  # noqa: E402

DEMO_TAG = "[demo]"
DEMO_IMPORT = "demo"

# --- Helpers ---


def _tag(note: str | None = None) -> str:
    """Return a notes value tagged as demo data."""
    if note:
        return f"{DEMO_TAG} {note}"
    return DEMO_TAG


def _last_id(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]


def _bank_hash(posted_date: str, amount: str, description: str) -> str:
    raw = f"{posted_date}|{amount}|{description}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _weekdays_in_range(start: date, end: date) -> list[date]:
    """Return all weekdays (Mon-Fri) between start and end inclusive."""
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# --- Main seeder ---


def seed(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    # Check for existing demo data
    existing = conn.execute(
        "SELECT COUNT(*) FROM client WHERE name LIKE ?", (f"%{DEMO_TAG}%",)
    ).fetchone()[0]
    if existing:
        print("  Demo data already loaded. Run 'make clean-test-data' first to re-seed.")
        conn.close()
        return

    random.seed(42)  # reproducible data
    today = date.today()
    year_ago = today.replace(year=today.year - 1, month=today.month, day=1)

    # --- Company & Consultant ---
    company = conn.execute("SELECT id FROM company LIMIT 1").fetchone()
    if not company:
        conn.execute(
            "INSERT INTO company (name, display_name, address, phone, email) "
            "VALUES ('Northwind Consulting LLC', 'Northwind Consulting', "
            "'742 Evergreen Terrace\nSpringfield, IL 62704', '555-0142', "
            "'hello@northwind.example.com')"
        )
        print("  Created company: Northwind Consulting LLC")

    consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if not consultant:
        conn.execute(
            "INSERT INTO consultant (name, email, phone) "
            "VALUES ('Alex Rivera', 'alex@northwind.example.com', '555-0143')"
        )
        print("  Created consultant: Alex Rivera")

    consultant_id = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()["id"]

    # =====================================================================
    # Client 1: Meridian Health Systems — $175/hr, biweekly, ~30 hrs/week
    # =====================================================================
    conn.execute(
        "INSERT INTO client (name, invoice_prefix, default_terms, payment_method, "
        "bill_to_address, bill_to_emails, cadence, payment_instructions) "
        "VALUES (?, 'MH', 'Net 30', 'ACH', "
        "'500 Meridian Blvd\nSuite 200\nChicago, IL 60601', "
        "'ap@meridian.example.com', 'biweekly', "
        "'ACH — Net 30\nRouting: 071000013\nAccount: ****4821')",
        (f"Meridian Health Systems {DEMO_TAG}",),
    )
    mh_id = _last_id(conn)
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (?, ?, ?, '175.00')",
        (mh_id, consultant_id, year_ago.isoformat()),
    )
    conn.execute(
        "INSERT INTO project (client_id, name, billing_type) "
        "VALUES (?, 'EHR Integration', 'T_AND_M')",
        (mh_id,),
    )
    mh_project = _last_id(conn)
    print("  Created client: Meridian Health Systems ($175/hr, biweekly)")

    # =====================================================================
    # Client 2: Cascade Analytics — $150/hr, monthly, ~10 hrs/week
    # =====================================================================
    conn.execute(
        "INSERT INTO client (name, invoice_prefix, default_terms, payment_method, "
        "bill_to_address, bill_to_emails, cadence, payment_instructions) "
        "VALUES (?, 'CA', 'Net 30', 'Check', "
        "'1200 Cascade Way\nSeattle, WA 98101', "
        "'billing@cascade.example.com', 'monthly', "
        "'Check — Net 30\nMail to: 742 Evergreen Terrace, Springfield IL 62704')",
        (f"Cascade Analytics {DEMO_TAG}",),
    )
    ca_id = _last_id(conn)
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (?, ?, ?, '150.00')",
        (ca_id, consultant_id, year_ago.isoformat()),
    )
    conn.execute(
        "INSERT INTO project (client_id, name, billing_type) "
        "VALUES (?, 'Data Pipeline', 'T_AND_M')",
        (ca_id,),
    )
    ca_project = _last_id(conn)
    print("  Created client: Cascade Analytics ($150/hr, monthly)")

    # =====================================================================
    # Time entries — 12 months
    # =====================================================================
    mh_descriptions = [
        "FHIR API endpoint implementation",
        "HL7 message parser updates",
        "Patient matching algorithm tuning",
        "EHR integration testing",
        "Architecture review with team",
        "Database migration scripts",
        "Performance optimization — query layer",
        "Security audit remediation",
        "Sprint planning and backlog grooming",
        "Code review — PR batch",
        "Deploy to staging + smoke tests",
        "Incident response — data sync",
    ]
    ca_descriptions = [
        "Pipeline architecture review",
        "ETL job optimization",
        "Dashboard KPI definitions",
        "Data quality rule implementation",
        "Stakeholder sync — analytics roadmap",
        "dbt model refactoring",
        "Snowflake cost analysis",
        "Documentation — data dictionary",
    ]

    mh_time_count = 0
    ca_time_count = 0

    # Generate month-by-month
    cursor_month = year_ago
    while cursor_month <= today.replace(day=1):
        if cursor_month.month == 12:
            next_month = cursor_month.replace(year=cursor_month.year + 1, month=1)
        else:
            next_month = cursor_month.replace(month=cursor_month.month + 1)
        month_end = min(next_month - timedelta(days=1), today)
        weekdays = _weekdays_in_range(cursor_month, month_end)

        for d in weekdays:
            # Meridian: ~6 hrs/day, slight variation
            mh_hours = round(random.uniform(5.0, 7.5), 1)
            conn.execute(
                "INSERT INTO time_entry (entry_date, consultant_id, client_id, "
                "project_id, hours, details, billable) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                (
                    d.isoformat(),
                    consultant_id,
                    mh_id,
                    mh_project,
                    str(mh_hours),
                    mh_descriptions[mh_time_count % len(mh_descriptions)],
                ),
            )
            mh_time_count += 1

            # Cascade: ~2 hrs/day, skip some days
            if random.random() < 0.6:
                ca_hours = round(random.uniform(1.0, 3.5), 1)
                conn.execute(
                    "INSERT INTO time_entry (entry_date, consultant_id, client_id, "
                    "project_id, hours, details, billable) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (
                        d.isoformat(),
                        consultant_id,
                        ca_id,
                        ca_project,
                        str(ca_hours),
                        ca_descriptions[ca_time_count % len(ca_descriptions)],
                    ),
                )
                ca_time_count += 1

        cursor_month = next_month

    # A few non-billable entries
    for offset in [7, 21, 45]:
        d = today - timedelta(days=offset)
        if d >= year_ago:
            conn.execute(
                "INSERT INTO time_entry (entry_date, consultant_id, client_id, "
                "project_id, hours, details, billable) "
                "VALUES (?, ?, ?, ?, '1.0', ?, 0)",
                (d.isoformat(), consultant_id, mh_id, mh_project, _tag("Internal tooling")),
            )

    print(f"  Created {mh_time_count} Meridian + {ca_time_count} Cascade time entries")

    # =====================================================================
    # Invoices — biweekly for MH, monthly for CA
    # =====================================================================
    def _create_invoices(
        client_id: int,
        prefix: str,
        rate: float,
        period_starts: list[date],
        period_ends: list[date],
    ) -> int:
        count = 0
        for ps, pe in zip(period_starts, period_ends, strict=False):
            # Don't invoice the current open period
            if pe >= today - timedelta(days=3):
                continue

            entries = conn.execute(
                "SELECT id, hours FROM time_entry "
                "WHERE client_id = ? AND billable = 1 AND invoice_id IS NULL "
                "AND entry_date >= ? AND entry_date <= ?",
                (client_id, ps.isoformat(), pe.isoformat()),
            ).fetchall()
            if not entries:
                continue

            total_hours = sum(float(e["hours"]) for e in entries)
            total_amount = round(total_hours * rate, 2)
            inv_number = f"{prefix}-{pe.isoformat()}"

            # Determine status based on age
            age_days = (today - pe).days
            if age_days > 45:
                status = "PAID"
            elif age_days > 14:
                status = "SUBMITTED"
            else:
                status = "DRAFT"

            conn.execute(
                "INSERT INTO invoice (invoice_number, client_id, consultant_id, "
                "billing_mode, invoice_date, period_start, period_end, total, "
                "status, notes_to_client) "
                "VALUES (?, ?, ?, 'T_AND_M', ?, ?, ?, ?, ?, ?)",
                (
                    inv_number,
                    client_id,
                    consultant_id,
                    pe.isoformat(),
                    ps.isoformat(),
                    pe.isoformat(),
                    str(total_amount),
                    status,
                    _tag(),
                ),
            )
            inv_id = _last_id(conn)

            # Set payment dates for PAID invoices
            if status == "PAID":
                pay_date = pe + timedelta(days=random.randint(15, 35))
                conn.execute(
                    "UPDATE invoice SET payment_received_date = ?, deposit_date = ? WHERE id = ?",
                    (pay_date.isoformat(), pay_date.isoformat(), inv_id),
                )

            # Link entries
            for e in entries:
                conn.execute(
                    "UPDATE time_entry SET invoice_id = ? WHERE id = ?",
                    (inv_id, e["id"]),
                )

            # Invoice lines
            for order, e in enumerate(entries):
                amt = round(float(e["hours"]) * rate, 2)
                conn.execute(
                    "INSERT INTO invoice_line (invoice_id, line_type, line_date, "
                    "description, quantity, unit_rate, amount, "
                    "source_time_entry_id, display_order) "
                    "VALUES (?, 'TIME', ?, 'Consulting', ?, ?, ?, ?, ?)",
                    (
                        inv_id,
                        ps.isoformat(),
                        str(e["hours"]),
                        str(rate),
                        str(amt),
                        e["id"],
                        order,
                    ),
                )
            count += 1
        return count

    # Biweekly periods for Meridian
    mh_starts, mh_ends = [], []
    d = year_ago
    while d < today:
        pe = d + timedelta(days=13)
        if pe > today:
            pe = today
        mh_starts.append(d)
        mh_ends.append(pe)
        d = pe + timedelta(days=1)

    mh_inv_count = _create_invoices(mh_id, "MH", 175.0, mh_starts, mh_ends)
    print(f"  Created {mh_inv_count} Meridian invoices (biweekly)")

    # Monthly periods for Cascade
    ca_starts, ca_ends = [], []
    cm = year_ago
    while cm <= today.replace(day=1):
        if cm.month == 12:
            nm = cm.replace(year=cm.year + 1, month=1)
        else:
            nm = cm.replace(month=cm.month + 1)
        ca_starts.append(cm)
        ca_ends.append(nm - timedelta(days=1))
        cm = nm

    ca_inv_count = _create_invoices(ca_id, "CA", 150.0, ca_starts, ca_ends)
    print(f"  Created {ca_inv_count} Cascade invoices (monthly)")

    # =====================================================================
    # Expenses — ~40 across the year
    # =====================================================================
    expense_templates = [
        ("GitHub", "software", "14.00", "BUSINESS"),
        ("Claude Pro", "software", "20.00", "BUSINESS"),
        ("AWS", "hosting", "156.00", "BUSINESS"),
        ("Vercel", "hosting", "20.00", "BUSINESS"),
        ("Figma", "software", "15.00", "BUSINESS"),
        ("Office supplies", "office", "47.50", "PERSONAL"),
        ("Client lunch", "meals", "62.30", "PERSONAL"),
        ("Printer ink", "office", "34.99", "PERSONAL"),
        ("Conference ticket", "education", "299.00", "BUSINESS"),
        ("Technical books", "education", "89.95", "PERSONAL"),
        ("Coworking day pass", "office", "35.00", "PERSONAL"),
        ("Uber to client site", "travel", "42.00", "PERSONAL"),
    ]

    exp_count = 0
    for month_offset in range(12):
        m = year_ago.month + month_offset
        y = year_ago.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        # 3-4 expenses per month
        num_expenses = random.randint(3, 4)
        for _ in range(num_expenses):
            tmpl = random.choice(expense_templates)
            vendor, category, amount, source = tmpl
            day = random.randint(1, 28)
            exp_date = date(y, m, day)
            if exp_date > today:
                continue

            # Vary amounts slightly
            amt = round(float(amount) * random.uniform(0.9, 1.1), 2)

            # Older personal expenses are reimbursed
            reimbursed = None
            if source == "PERSONAL" and (today - exp_date).days > 30:
                reimbursed = (exp_date + timedelta(days=random.randint(7, 21))).isoformat()

            conn.execute(
                "INSERT INTO expense (incurred_date, consultant_id, vendor, "
                "category, amount, payment_source, reimbursed_date, notes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    exp_date.isoformat(),
                    consultant_id,
                    vendor,
                    category,
                    str(amt),
                    source,
                    reimbursed,
                    _tag(),
                ),
            )
            exp_count += 1

    print(f"  Created {exp_count} expenses")

    # =====================================================================
    # Payroll — semi-monthly (1st and 15th)
    # =====================================================================
    payroll_count = 0
    cm = year_ago
    while cm <= today.replace(day=1):
        for pay_day in [15, 28]:
            y, m = cm.year, cm.month
            pd = date(y, m, pay_day)
            if pd > today:
                continue

            if pay_day == 15:
                ps = date(y, m, 1)
                pe = date(y, m, 15)
            else:
                ps = date(y, m, 16)
                pe = date(y, m, 28)

            gross = "8000.00"
            conn.execute(
                "INSERT INTO payroll_run (pay_date, period_start, period_end, "
                "gross_wages, employee_fica, employer_fica, "
                "federal_withholding, state_withholding, "
                "sehi_w2_amount, net_pay, tax_year, notes) "
                "VALUES (?, ?, ?, ?, '612.00', '612.00', '1400.00', "
                "'395.00', '425.00', '5168.00', ?, ?)",
                (
                    pd.isoformat(),
                    ps.isoformat(),
                    pe.isoformat(),
                    gross,
                    pd.year,
                    _tag(),
                ),
            )
            payroll_count += 1

        if cm.month == 12:
            cm = cm.replace(year=cm.year + 1, month=1)
        else:
            cm = cm.replace(month=cm.month + 1)

    print(f"  Created {payroll_count} payroll runs (semi-monthly)")

    # =====================================================================
    # Distributions — every 2 months
    # =====================================================================
    dist_count = 0
    for month_offset in range(0, 12, 2):
        m = year_ago.month + month_offset
        y = year_ago.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        dist_date = date(y, m, 20)
        if dist_date > today:
            continue
        amount = str(random.choice([3000, 4000, 5000]))
        conn.execute(
            "INSERT INTO distribution (distribution_date, amount, tax_year, notes) "
            "VALUES (?, ?, ?, ?)",
            (dist_date.isoformat(), amount, dist_date.year, _tag()),
        )
        dist_count += 1

    print(f"  Created {dist_count} distributions")

    # =====================================================================
    # Health insurance — monthly
    # =====================================================================
    hi_count = 0
    cm = year_ago
    while cm <= today.replace(day=1):
        coverage_month = f"{cm.year}-{cm.month:02d}"
        if cm > today.replace(day=1):
            break
        transfer_date = date(cm.year, cm.month, 25)
        if transfer_date > today:
            transfer_date = None
        conn.execute(
            "INSERT INTO health_insurance_payment "
            "(coverage_month, premium_amount, tax_year, "
            "business_to_personal_transfer_date, notes) "
            "VALUES (?, '892.00', ?, ?, ?)",
            (
                coverage_month,
                cm.year,
                transfer_date.isoformat() if transfer_date else None,
                _tag(),
            ),
        )
        hi_count += 1
        if cm.month == 12:
            cm = cm.replace(year=cm.year + 1, month=1)
        else:
            cm = cm.replace(month=cm.month + 1)

    print(f"  Created {hi_count} health insurance payments")

    # =====================================================================
    # Estimated tax payments — quarterly (federal + state)
    # =====================================================================
    et_count = 0
    quarters = [
        ("Q1", 4, 15),
        ("Q2", 6, 15),
        ("Q3", 9, 15),
        ("Q4", 1, 15),  # Q4 due Jan 15 of next year
    ]
    for year in sorted({year_ago.year, today.year}):
        for quarter, due_month, due_day in quarters:
            due_year = year + 1 if quarter == "Q4" else year
            due = date(due_year, due_month, due_day)
            if due > today or due < year_ago:
                continue

            for jurisdiction, amount in [("FEDERAL", "4500.00"), ("IL", "1200.00")]:
                paid = due - timedelta(days=random.randint(0, 5))
                conn.execute(
                    "INSERT INTO estimated_tax_payment "
                    "(jurisdiction, tax_year, quarter, due_date, amount, "
                    "paid_date, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        jurisdiction,
                        year,
                        quarter,
                        due.isoformat(),
                        amount,
                        paid.isoformat(),
                        _tag(),
                    ),
                )
                et_count += 1

    print(f"  Created {et_count} estimated tax payments")

    # =====================================================================
    # Bank transactions — monthly batches
    # =====================================================================
    bt_count = 0
    cm = year_ago
    while cm <= today.replace(day=1):
        y, m = cm.year, cm.month
        month_prefix = f"{y}-{m:02d}"

        # Client payments (income)
        for client_name, amount in [
            ("Meridian Health Systems", "18000.00"),
            ("Cascade Analytics", "6500.00"),
        ]:
            pd = date(y, m, random.randint(5, 15))
            if pd > today:
                continue
            desc = f"Zelle payment from {client_name}"
            h = _bank_hash(pd.isoformat(), amount, desc)
            scat = (_suggest_category(desc) or (None,))[0]
            conn.execute(
                "INSERT OR IGNORE INTO bank_transaction "
                "(posted_date, amount, description, bank_type, tax_year, "
                "import_hash, suggested_category, import_file) "
                "VALUES (?, ?, ?, 'ACH_CREDIT', ?, ?, ?, ?)",
                (pd.isoformat(), amount, desc, y, h, scat, DEMO_IMPORT),
            )
            bt_count += 1

        # Payroll debits (2 per month)
        for pay_day in [15, 28]:
            pd = date(y, m, pay_day)
            if pd > today:
                continue
            for desc, amt in [
                ("PAYCHEX CO ENTRY DESCR:NET", "-5168.00"),
                ("PAYCHEX CO ENTRY DESCR:TAX", "-2407.00"),
            ]:
                h = _bank_hash(pd.isoformat(), amt, desc + month_prefix)
                scat = (_suggest_category(desc) or (None,))[0]
                conn.execute(
                    "INSERT OR IGNORE INTO bank_transaction "
                    "(posted_date, amount, description, bank_type, tax_year, "
                    "import_hash, suggested_category, import_file) "
                    "VALUES (?, ?, ?, 'MISC_DEBIT', ?, ?, ?, ?)",
                    (pd.isoformat(), amt, desc, y, h, scat, DEMO_IMPORT),
                )
                bt_count += 1

        # Software/hosting charges
        for desc, amt in [
            ("GITHUB SUBSCRIPTION", "-14.00"),
            ("CLAUDE.AI SUBSCRIPTION", "-20.00"),
            ("AMAZON WEB SERVICES", "-156.00"),
        ]:
            pd = date(y, m, random.randint(1, 5))
            if pd > today:
                continue
            h = _bank_hash(pd.isoformat(), amt, desc + month_prefix)
            scat = (_suggest_category(desc) or (None,))[0]
            conn.execute(
                "INSERT OR IGNORE INTO bank_transaction "
                "(posted_date, amount, description, bank_type, tax_year, "
                "import_hash, suggested_category, import_file) "
                "VALUES (?, ?, ?, 'DEBIT_CARD', ?, ?, ?, ?)",
                (pd.isoformat(), amt, desc, y, h, scat, DEMO_IMPORT),
            )
            bt_count += 1

        # Distribution (every other month)
        if m % 2 == 0:
            pd = date(y, m, 20)
            if pd <= today:
                desc = "Online Transfer to CHK ...5678"
                h = _bank_hash(pd.isoformat(), "-4000.00", desc + month_prefix)
                scat = (_suggest_category(desc) or (None,))[0]
                conn.execute(
                    "INSERT OR IGNORE INTO bank_transaction "
                    "(posted_date, amount, description, bank_type, tax_year, "
                    "import_hash, suggested_category, import_file) "
                    "VALUES (?, '-4000.00', ?, 'ACCT_XFER', ?, ?, ?, ?)",
                    (pd.isoformat(), desc, y, h, scat, DEMO_IMPORT),
                )
                bt_count += 1

        if cm.month == 12:
            cm = cm.replace(year=cm.year + 1, month=1)
        else:
            cm = cm.replace(month=cm.month + 1)

    print(f"  Created {bt_count} bank transactions")

    conn.commit()
    conn.close()

    print("\n  Demo data loaded. Start the app with: make run")
    print("  Remove demo data with: make clean-test-data\n")


def main() -> None:
    db_path = settings.db_path
    db_dir = Path(db_path).parent
    db_dir.mkdir(parents=True, exist_ok=True)

    if not Path(db_path).exists():
        print(f"  Database not found at {db_path}")
        print("  Running migrations first...")
        from scripts.bootstrap import _run_migrations

        _run_migrations(db_path)

    print(f"\nSeeding demo data into {db_path}...\n")
    seed(db_path)


if __name__ == "__main__":
    main()
