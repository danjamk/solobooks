"""Unit tests for expense reimbursement tracking."""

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
    conn.commit()
    yield conn
    conn.close()


def _add_personal_expense(db, incurred_date, amount, vendor="Test Vendor"):
    from app.services.expenses import create_expense

    return create_expense(
        db,
        incurred_date,
        amount,
        vendor=vendor,
        category="software",
        payment_source="PERSONAL",
    )


def _add_business_expense(db, incurred_date, amount):
    from app.services.expenses import create_expense

    return create_expense(
        db,
        incurred_date,
        amount,
        category="software",
        payment_source="BUSINESS",
    )


def test_get_unreimbursed_expenses(db):
    from app.services.expenses import get_unreimbursed_expenses

    _add_personal_expense(db, date(2026, 4, 1), "50.00")
    _add_personal_expense(db, date(2026, 4, 15), "75.00")
    _add_business_expense(db, date(2026, 4, 10), "100.00")

    result = get_unreimbursed_expenses(db)
    assert result["count"] == 2
    assert result["total"] == 125.00
    # Only PERSONAL, no BUSINESS
    sources = {e["payment_source"] for e in result["expenses"]}
    assert sources == {"PERSONAL"}


def test_get_unreimbursed_excludes_reimbursed(db):
    from app.services.expenses import get_unreimbursed_expenses, mark_reimbursed

    e1 = _add_personal_expense(db, date(2026, 4, 1), "50.00")
    _add_personal_expense(db, date(2026, 4, 15), "75.00")
    mark_reimbursed(db, e1["id"], date(2026, 4, 20))

    result = get_unreimbursed_expenses(db)
    assert result["count"] == 1
    assert result["total"] == 75.00


def test_get_unreimbursed_empty(db):
    from app.services.expenses import get_unreimbursed_expenses

    result = get_unreimbursed_expenses(db)
    assert result["count"] == 0
    assert result["total"] == 0
    assert result["expenses"] == []


def test_record_reimbursement_batch(db):
    from app.services.expenses import record_reimbursement

    e1 = _add_personal_expense(db, date(2026, 4, 1), "50.00")
    e2 = _add_personal_expense(db, date(2026, 4, 15), "75.00")

    result = record_reimbursement(db, [e1["id"], e2["id"]], date(2026, 5, 1))
    assert result["count"] == 2
    assert result["total_reimbursed"] == 125.00
    assert result["reimbursed_date"] == "2026-05-01"
    for e in result["expenses"]:
        assert e["reimbursed_date"] == "2026-05-01"


def test_record_reimbursement_empty_list(db):
    from app.services.expenses import record_reimbursement

    with pytest.raises(ValueError, match="No expense IDs"):
        record_reimbursement(db, [])


def test_record_reimbursement_rejects_business(db):
    from app.services.expenses import record_reimbursement

    e = _add_business_expense(db, date(2026, 4, 1), "100.00")
    with pytest.raises(ValueError, match="BUSINESS"):
        record_reimbursement(db, [e["id"]])


def test_record_reimbursement_rejects_already_reimbursed(db):
    from app.services.expenses import mark_reimbursed, record_reimbursement

    e = _add_personal_expense(db, date(2026, 4, 1), "50.00")
    mark_reimbursed(db, e["id"], date(2026, 4, 20))

    with pytest.raises(ValueError, match="already reimbursed"):
        record_reimbursement(db, [e["id"]])


def test_record_reimbursement_rejects_not_found(db):
    from app.services.expenses import record_reimbursement

    with pytest.raises(ValueError, match="not found"):
        record_reimbursement(db, [999])


def test_record_reimbursement_atomic_validation(db):
    """If any expense in the batch is invalid, none get updated."""
    from app.services.expenses import get_unreimbursed_expenses, record_reimbursement

    e1 = _add_personal_expense(db, date(2026, 4, 1), "50.00")
    e2 = _add_business_expense(db, date(2026, 4, 10), "100.00")

    with pytest.raises(ValueError, match="BUSINESS"):
        record_reimbursement(db, [e1["id"], e2["id"]])

    # e1 should still be unreimbursed
    result = get_unreimbursed_expenses(db)
    assert result["count"] == 1
    assert result["expenses"][0]["id"] == e1["id"]
