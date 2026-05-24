"""Unit tests for the invoicing service."""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest


@pytest.fixture()
def db(tmp_path):
    """Temp DB with schema and seed data for invoicing tests."""
    db_path = str(tmp_path / "test.db")
    migrations_dir = Path(__file__).resolve().parent.parent.parent / "migrations"
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    for sql_file in sorted(migrations_dir.glob("*.sql")):
        conn.executescript(sql_file.read_text())
    conn.commit()

    # Seed: consultant, client, rate, project
    conn.execute("INSERT INTO consultant (id, name, email) VALUES (1, 'Alex', 'alex@test.com')")
    conn.execute(
        "INSERT INTO client (id, name, invoice_prefix, default_terms) "
        "VALUES (1, 'Acme Corp', 'AC', 'Net 30')"
    )
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (1, 1, '2025-01-01', 150)"
    )
    conn.execute(
        "INSERT INTO project (id, client_id, name, billing_type) "
        "VALUES (1, 1, 'General', 'T_AND_M')"
    )

    # Seed: 5 time entries across 2 weeks
    entries = [
        ("2025-03-01", 4.0, "Setup project"),
        ("2025-03-02", 6.5, "API design"),
        ("2025-03-03", 3.0, "Code review"),
        ("2025-03-08", 5.0, "Implementation"),
        ("2025-03-09", 2.5, "Testing"),
    ]
    for d, hrs, details in entries:
        conn.execute(
            "INSERT INTO time_entry "
            "(entry_date, consultant_id, client_id, project_id, hours, details, billable) "
            "VALUES (?, 1, 1, 1, ?, ?, 1)",
            (d, hrs, details),
        )
    conn.commit()

    yield conn, db_path
    conn.close()


def test_create_invoice_basic(db):
    from app.services.invoicing import create_invoice

    conn, _ = db
    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )

    assert result["invoice_number"] == "AC-2025-03-09"
    assert result["line_count"] == 5
    assert Decimal(result["total"]) == Decimal("21.0") * Decimal("150")

    # Time entries should be frozen
    unfrozen = conn.execute(
        "SELECT COUNT(*) FROM time_entry WHERE invoice_id IS NULL AND client_id = 1"
    ).fetchone()[0]
    assert unfrozen == 0


def test_create_invoice_no_entries(db):
    from app.services.invoicing import create_invoice

    conn, _ = db
    with pytest.raises(ValueError, match="No unbilled entries"):
        create_invoice(
            conn,
            client_id=1,
            period_start=date(2025, 6, 1),
            period_end=date(2025, 6, 30),
        )


def test_create_invoice_no_double_billing(db):
    from app.services.invoicing import create_invoice

    conn, _ = db
    create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )

    # Same period should fail (entries are frozen)
    with pytest.raises(ValueError):
        create_invoice(
            conn,
            client_id=1,
            period_start=date(2025, 3, 1),
            period_end=date(2025, 3, 9),
        )


def test_status_transitions(db):
    from app.services.invoicing import (
        create_invoice,
        mark_paid,
        submit_invoice,
    )

    conn, _ = db
    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )
    inv_id = result["id"]

    # DRAFT → SUBMITTED
    submit_invoice(conn, inv_id)
    status = conn.execute("SELECT status FROM invoice WHERE id = ?", (inv_id,)).fetchone()[0]
    assert status == "SUBMITTED"

    # Can't go back to DRAFT
    with pytest.raises(ValueError, match="Cannot transition"):
        submit_invoice(conn, inv_id)

    # SUBMITTED → PAID
    mark_paid(conn, inv_id, date(2025, 4, 1), reference="CHK-123")
    row = conn.execute(
        "SELECT status, payment_received_date, payment_reference FROM invoice WHERE id = ?",
        (inv_id,),
    ).fetchone()
    assert row[0] == "PAID"
    assert row[1] == "2025-04-01"
    assert row[2] == "CHK-123"


def test_void_invoice_unlinks_entries(db):
    from app.services.invoicing import create_invoice, void_invoice

    conn, _ = db
    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )
    inv_id = result["id"]

    # All entries should be linked
    linked = conn.execute(
        "SELECT COUNT(*) FROM time_entry WHERE invoice_id = ?", (inv_id,)
    ).fetchone()[0]
    assert linked == 5

    # Void
    void_invoice(conn, inv_id)

    status = conn.execute("SELECT status FROM invoice WHERE id = ?", (inv_id,)).fetchone()[0]
    assert status == "VOIDED"

    # Entries should be unlinked (available for re-billing)
    unlinked = conn.execute(
        "SELECT COUNT(*) FROM time_entry WHERE invoice_id IS NULL AND client_id = 1"
    ).fetchone()[0]
    assert unlinked == 5


def test_get_invoice_detail(db):
    from app.services.invoicing import create_invoice, get_invoice_detail

    conn, _ = db
    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
        notes="Test note",
    )

    detail = get_invoice_detail(conn, result["id"])

    assert detail["invoice"]["invoice_number"] == "AC-2025-03-09"
    assert detail["client"]["name"] == "Acme Corp"
    assert detail["consultant"]["name"] == "Alex"
    assert len(detail["lines"]) == 5
    assert detail["hourly_rate"] == "150"
    assert detail["invoice"]["notes_to_client"] == "Test note"


def test_invoice_detail_includes_pdf_prefix(db):
    from app.services.invoicing import create_invoice, get_invoice_detail

    conn, _ = db
    conn.execute("UPDATE client SET pdf_filename_prefix = 'My Invoice' WHERE id = 1")
    conn.commit()

    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )
    detail = get_invoice_detail(conn, result["id"])

    prefix = detail["client"].get("pdf_filename_prefix") or ""
    inv_num = detail["invoice"]["invoice_number"]
    stem = f"{prefix} {inv_num}" if prefix else inv_num
    assert stem == "My Invoice AC-2025-03-09"


def test_invoice_detail_no_pdf_prefix(db):
    from app.services.invoicing import create_invoice, get_invoice_detail

    conn, _ = db
    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )
    detail = get_invoice_detail(conn, result["id"])

    prefix = detail["client"].get("pdf_filename_prefix") or ""
    inv_num = detail["invoice"]["invoice_number"]
    stem = f"{prefix} {inv_num}" if prefix else inv_num
    assert stem == "AC-2025-03-09"


def test_rate_by_entry_date(db):
    """Rate effective on entry date is used, not the latest rate."""
    from app.services.invoicing import create_invoice

    conn, _ = db

    # Add a rate increase effective 2025-03-05
    # Before: $150/hr, After: $200/hr
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (1, 1, '2025-03-05', 200)"
    )
    conn.commit()

    result = create_invoice(
        conn,
        client_id=1,
        period_start=date(2025, 3, 1),
        period_end=date(2025, 3, 9),
    )

    # Entries on 3/1, 3/2, 3/3 → $150/hr (13.5 hrs = $2,025)
    # Entries on 3/8, 3/9 → $200/hr (7.5 hrs = $1,500)
    expected = Decimal("13.5") * Decimal("150") + Decimal("7.5") * Decimal("200")
    assert Decimal(result["total"]) == expected

    # Verify individual line rates
    lines = conn.execute(
        "SELECT unit_rate, line_date FROM invoice_line WHERE invoice_id = ? ORDER BY display_order",
        (result["id"],),
    ).fetchall()

    for line in lines:
        if line[1] < "2025-03-05":
            assert Decimal(str(line[0])) == Decimal("150")
        else:
            assert Decimal(str(line[0])) == Decimal("200")
