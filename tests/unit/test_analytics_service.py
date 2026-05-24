"""Unit tests for the analytics service."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest


@pytest.fixture()
def db(tmp_path):
    """Temp DB with schema, seed data, and some activity."""
    db_path = str(tmp_path / "test.db")
    migrations_dir = Path(__file__).resolve().parent.parent.parent / "migrations"
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    for sql_file in sorted(migrations_dir.glob("*.sql")):
        conn.executescript(sql_file.read_text())
    conn.commit()

    conn.execute("INSERT INTO consultant (id, name, email) VALUES (1, 'Alex', 'alex@test.com')")
    conn.execute(
        "INSERT INTO client (id, name, invoice_prefix, default_terms) "
        "VALUES (1, 'Acme Corp', 'AC', 'Net 30')"
    )
    conn.execute(
        "INSERT INTO client (id, name, invoice_prefix, default_terms) "
        "VALUES (2, 'Beta Inc', 'BI', 'Net 15')"
    )
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (1, 1, '2025-01-01', 150)"
    )
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (2, 1, '2025-01-01', 100)"
    )

    # Time entries
    for d, cid, hrs in [
        ("2025-03-01", 1, 8),
        ("2025-03-02", 1, 6),
        ("2025-03-05", 2, 4),
        ("2025-03-06", 2, 5),
    ]:
        conn.execute(
            "INSERT INTO time_entry (entry_date, consultant_id, client_id, hours, billable) "
            "VALUES (?, 1, ?, ?, 1)",
            (d, cid, hrs),
        )

    # A paid invoice
    conn.execute(
        "INSERT INTO invoice (invoice_number, client_id, consultant_id, "
        "billing_mode, invoice_date, total, status) "
        "VALUES ('AC-2025-03-15', 1, 1, 'T_AND_M', '2025-03-15', 2100, 'PAID')"
    )

    # An expense
    conn.execute(
        "INSERT INTO expense (incurred_date, consultant_id, amount, "
        "vendor, category) VALUES ('2025-03-10', 1, 49.99, 'AWS', 'Software')"
    )

    conn.commit()
    yield conn
    conn.close()


def test_get_revenue_by_client(db):
    from app.services.analytics import get_revenue_by_client

    result = get_revenue_by_client(db, start=date(2025, 3, 1), end=date(2025, 3, 31))
    assert len(result) == 2
    # Acme: 14 hrs × $150 = $2100
    acme = next(r for r in result if r["client_name"] == "Acme Corp")
    assert acme["hours"] == 14.0
    assert acme["revenue"] == 2100.0
    # Beta: 9 hrs × $100 = $900
    beta = next(r for r in result if r["client_name"] == "Beta Inc")
    assert beta["hours"] == 9.0
    assert beta["revenue"] == 900.0


def test_get_effective_rate(db):
    from app.services.analytics import get_effective_rate

    # Overall: (14×150 + 9×100) / (14+9) = 3000/23 ≈ 130.43
    result = get_effective_rate(db, start=date(2025, 3, 1), end=date(2025, 3, 31))
    assert result["total_hours"] == 23.0
    assert result["total_revenue"] == 3000.0
    assert result["effective_rate"] == 130.43

    # Per-client
    acme = get_effective_rate(db, client_id=1, start=date(2025, 3, 1), end=date(2025, 3, 31))
    assert acme["effective_rate"] == 150.0


def test_get_pnl_summary(db):
    from app.services.analytics import get_pnl_summary

    result = get_pnl_summary(db, start=date(2025, 3, 1), end=date(2025, 3, 31))
    assert result["revenue"] == 2100.0  # only PAID/SUBMITTED invoices
    assert result["expenses"] == 49.99
    assert result["net_income"] == 2050.01
    assert "PAID" in result["revenue_by_status"]
    assert len(result["expenses_by_category"]) == 1
    assert result["expenses_by_category"][0]["category"] == "Software"


def test_get_dashboard_stats(db):
    from app.services.analytics import get_dashboard_stats

    result = get_dashboard_stats(db, period="all")
    assert result["total_hours"] == 23.0
    assert result["total_revenue"] == 2100.0
    assert result["total_expenses"] == 49.99
    assert len(result["uninvoiced"]) > 0
