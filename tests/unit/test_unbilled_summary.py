"""Tests for get_unbilled_summary service function."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest


@pytest.fixture()
def db(tmp_path):
    """Temp DB with schema and seed data."""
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
        "VALUES (2, 1, '2025-01-01', 125)"
    )
    conn.commit()
    yield conn
    conn.close()


def _add_entry(db, entry_date, client_id, hours, billable=True):
    from app.services.time import create_time_entry

    return create_time_entry(db, entry_date, client_id, str(hours), billable=billable)


def test_single_client_summary(db):
    from app.services.time import get_unbilled_summary

    # Mon 2025-03-03 through Fri 2025-03-07
    _add_entry(db, date(2025, 3, 3), 1, 4)
    _add_entry(db, date(2025, 3, 4), 1, 3)
    _add_entry(db, date(2025, 3, 5), 1, 5)

    result = get_unbilled_summary(db, end=date(2025, 3, 7))

    assert len(result["clients"]) == 1
    assert result["total_hours"] == 12.0
    assert result["total_dollars"] == 12.0 * 150
    assert result["first_date"] == "2025-03-03"
    # Mon-Fri from 3/3 to 3/7 = 5 weekdays
    assert result["weekday_count"] == 5
    assert result["avg_hours_per_weekday"] == round(12.0 / 5, 2)


def test_multi_client_summary(db):
    from app.services.time import get_unbilled_summary

    _add_entry(db, date(2025, 3, 3), 1, 4)
    _add_entry(db, date(2025, 3, 4), 2, 6)

    result = get_unbilled_summary(db, end=date(2025, 3, 7))

    assert len(result["clients"]) == 2
    assert result["total_hours"] == 10.0
    assert result["total_dollars"] == 4 * 150 + 6 * 125


def test_client_filter(db):
    from app.services.time import get_unbilled_summary

    _add_entry(db, date(2025, 3, 3), 1, 4)
    _add_entry(db, date(2025, 3, 4), 2, 6)

    result = get_unbilled_summary(db, client_id=1, end=date(2025, 3, 7))

    assert len(result["clients"]) == 1
    assert result["clients"][0]["client_name"] == "Acme Corp"
    assert result["total_hours"] == 4.0


def test_date_filters(db):
    from app.services.time import get_unbilled_summary

    _add_entry(db, date(2025, 3, 3), 1, 4)
    _add_entry(db, date(2025, 4, 1), 1, 3)

    result = get_unbilled_summary(db, start=date(2025, 3, 1), end=date(2025, 3, 31))

    assert result["total_hours"] == 4.0
    assert len(result["clients"]) == 1


def test_weekend_work_increases_average(db):
    """Weekend hours increase the numerator but not the denominator."""
    from app.services.time import get_unbilled_summary

    # Mon 3/3: 4h, Sat 3/8: 6h
    _add_entry(db, date(2025, 3, 3), 1, 4)
    _add_entry(db, date(2025, 3, 8), 1, 6)  # Saturday

    # end=3/9 (Sunday): weekdays from 3/3 to 3/9 = Mon-Fri = 5
    result = get_unbilled_summary(db, end=date(2025, 3, 9))

    assert result["total_hours"] == 10.0
    assert result["weekday_count"] == 5
    # 10 hours / 5 weekdays = 2.0
    assert result["avg_hours_per_weekday"] == 2.0


def test_excludes_invoiced_entries(db):
    from app.services.time import get_unbilled_summary

    entry = _add_entry(db, date(2025, 3, 3), 1, 4)

    # Create invoice and attach
    cur = db.execute(
        "INSERT INTO invoice (invoice_number, client_id, consultant_id, "
        "billing_mode, invoice_date, total, status) "
        "VALUES ('TEST-001', 1, 1, 'T_AND_M', '2025-03-15', 600, 'DRAFT')"
    )
    db.commit()
    db.execute(
        "UPDATE time_entry SET invoice_id = ? WHERE id = ?",
        (cur.lastrowid, entry["id"]),
    )
    db.commit()

    result = get_unbilled_summary(db, end=date(2025, 3, 31))
    assert result["total_hours"] == 0
    assert len(result["clients"]) == 0


def test_excludes_written_off_entries(db):
    from app.services.time import get_unbilled_summary, write_off_time_entry

    entry = _add_entry(db, date(2025, 3, 3), 1, 4)
    write_off_time_entry(db, entry["id"])

    result = get_unbilled_summary(db, end=date(2025, 3, 31))
    assert result["total_hours"] == 0
    assert len(result["clients"]) == 0


def test_excludes_non_billable_entries(db):
    from app.services.time import get_unbilled_summary

    _add_entry(db, date(2025, 3, 3), 1, 4, billable=False)

    result = get_unbilled_summary(db, end=date(2025, 3, 31))
    assert result["total_hours"] == 0
    assert len(result["clients"]) == 0


def test_empty_summary(db):
    from app.services.time import get_unbilled_summary

    result = get_unbilled_summary(db, end=date(2025, 3, 31))

    assert result["total_hours"] == 0
    assert result["total_dollars"] == 0
    assert result["clients"] == []
    assert result["first_date"] is None
    assert result["weekday_count"] == 0
    assert result["avg_hours_per_weekday"] == 0
