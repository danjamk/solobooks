"""Unit tests for the reconciliation service."""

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


def _add_bank_txn(db, posted_date, amount, description, bank_type="ACH_CREDIT"):
    """Helper to insert a bank transaction."""
    import hashlib

    raw = f"{posted_date}|{amount}|{description}"
    row_hash = hashlib.sha256(raw.encode()).hexdigest()[:16]
    cur = db.execute(
        "INSERT INTO bank_transaction "
        "(posted_date, amount, description, bank_type, tax_year, import_hash) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (posted_date, str(amount), description, bank_type, int(posted_date[:4]), row_hash),
    )
    db.commit()
    return cur.lastrowid


def test_empty_month(db):
    from app.services.reconciliation import get_monthly_reconciliation

    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["month"] == "2026-04"
    assert result["cash_flow"]["total_credits"] == 0
    assert result["cash_flow"]["total_debits"] == 0
    assert result["bank_transactions"]["total_count"] == 0
    assert result["uncategorized_transactions"] == []


def test_bank_transactions_summary(db):
    from app.services.reconciliation import get_monthly_reconciliation

    _add_bank_txn(db, "2026-04-03", 5000.00, "Client payment")
    _add_bank_txn(db, "2026-04-15", -100.00, "Software sub", "DEBIT_CARD")

    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["cash_flow"]["total_credits"] == 5000.00
    assert result["cash_flow"]["total_debits"] == -100.00
    assert result["cash_flow"]["net_change"] == 4900.00
    assert result["bank_transactions"]["total_count"] == 2
    assert result["bank_transactions"]["uncategorized_count"] == 2


def test_categorized_breakdown(db):
    from app.services.banking import categorize_bank_transaction
    from app.services.reconciliation import get_monthly_reconciliation

    t1 = _add_bank_txn(db, "2026-04-03", 5000.00, "Client pay")
    t2 = _add_bank_txn(db, "2026-04-15", -100.00, "Software sub")
    categorize_bank_transaction(db, t1, "income")
    categorize_bank_transaction(db, t2, "software")

    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["bank_transactions"]["categorized_count"] == 2
    assert result["bank_transactions"]["uncategorized_count"] == 0
    assert "income" in result["bank_transactions"]["by_category"]
    assert "software" in result["bank_transactions"]["by_category"]


def test_payroll_matching(db):
    from app.services.banking import categorize_bank_transaction
    from app.services.payroll import record_payroll_run
    from app.services.reconciliation import get_monthly_reconciliation

    pr = record_payroll_run(
        db,
        pay_date=date(2026, 4, 25),
        period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 30),
        gross_wages="16000.00",
        employee_fica="1224.00",
        employer_fica="1224.00",
        federal_withholding="2800.00",
        state_withholding="790.00",
        net_pay="11186.00",
        tax_year=2026,
    )

    t1 = _add_bank_txn(db, "2026-04-25", -11186.00, "Payroll net pay", "MISC_DEBIT")
    categorize_bank_transaction(
        db,
        t1,
        "payroll",
        matched_entity_type="payroll_run",
        matched_entity_id=pr["id"],
    )

    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["payroll"]["summary"]["count"] == 1
    assert result["payroll"]["summary"]["total_gross"] == 16000.00
    assert result["payroll"]["summary"]["matched_count"] == 1
    assert result["payroll"]["summary"]["unmatched_count"] == 0


def test_payroll_unmatched(db):
    from app.services.payroll import record_payroll_run
    from app.services.reconciliation import get_monthly_reconciliation

    record_payroll_run(
        db,
        pay_date=date(2026, 4, 25),
        period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 30),
        gross_wages="16000.00",
        employee_fica="1224.00",
        employer_fica="1224.00",
        federal_withholding="2800.00",
        state_withholding="790.00",
        net_pay="11186.00",
        tax_year=2026,
    )

    # No matching bank transaction
    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["payroll"]["summary"]["unmatched_count"] == 1


def test_distributions_included(db):
    from app.services.reconciliation import get_monthly_reconciliation
    from app.services.scorp import record_distribution

    record_distribution(db, date(2026, 4, 15), "5000.00", 2026)

    result = get_monthly_reconciliation(db, 2026, 4)
    assert len(result["distributions"]) == 1
    assert result["distributions"][0]["amount"] == "5000.00"


def test_sehi_included(db):
    from app.services.reconciliation import get_monthly_reconciliation
    from app.services.scorp import record_health_insurance_payment

    record_health_insurance_payment(db, "2026-04", "800.00", 2026)

    result = get_monthly_reconciliation(db, 2026, 4)
    assert len(result["sehi_payments"]) == 1


def test_estimated_tax_included(db):
    from app.services.reconciliation import get_monthly_reconciliation
    from app.services.scorp import record_estimated_tax_payment

    record_estimated_tax_payment(
        db,
        "FEDERAL",
        2026,
        "Q1",
        date(2026, 4, 15),
        "5000.00",
        paid_date=date(2026, 4, 10),
    )

    result = get_monthly_reconciliation(db, 2026, 4)
    assert len(result["estimated_tax_payments"]) == 1


def test_month_filtering(db):
    """Transactions from other months are excluded."""
    from app.services.reconciliation import get_monthly_reconciliation

    _add_bank_txn(db, "2026-03-31", 1000.00, "March payment")
    _add_bank_txn(db, "2026-04-01", 2000.00, "April payment")
    _add_bank_txn(db, "2026-05-01", 3000.00, "May payment")

    result = get_monthly_reconciliation(db, 2026, 4)
    assert result["bank_transactions"]["total_count"] == 1
    assert result["cash_flow"]["total_credits"] == 2000.00
