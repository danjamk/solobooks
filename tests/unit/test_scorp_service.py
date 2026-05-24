"""Unit tests for the S-Corp service (distributions, SEHI, estimated taxes)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest


@pytest.fixture()
def db(tmp_path):
    """Temp DB with schema applied."""
    db_path = str(tmp_path / "test.db")
    migrations_dir = Path(__file__).resolve().parent.parent.parent / "migrations"
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    for sql_file in sorted(migrations_dir.glob("*.sql")):
        conn.executescript(sql_file.read_text())
    conn.commit()
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------


def test_record_distribution(db):
    from app.services.scorp import record_distribution

    result = record_distribution(db, date(2026, 5, 1), "5000.00", 2026)
    assert result["id"] is not None
    assert result["amount"] == "5000.00"
    assert result["distribution_date"] == "2026-05-01"
    assert result["tax_year"] == 2026


def test_record_distribution_with_notes(db):
    from app.services.scorp import record_distribution

    result = record_distribution(db, date(2026, 5, 1), "5000.00", 2026, notes="May distribution")
    assert result["notes"] == "May distribution"


def test_list_distributions_cumulative(db):
    from app.services.scorp import list_distributions, record_distribution

    record_distribution(db, date(2026, 4, 15), "3000.00", 2026)
    record_distribution(db, date(2026, 5, 15), "5000.00", 2026)
    record_distribution(db, date(2026, 6, 15), "4000.00", 2026)

    result = list_distributions(db, tax_year=2026)
    assert result["count"] == 3
    assert result["total"] == 12000.00
    # Running cumulative
    assert result["distributions"][0]["cumulative_total"] == 3000.00
    assert result["distributions"][1]["cumulative_total"] == 8000.00
    assert result["distributions"][2]["cumulative_total"] == 12000.00


def test_list_distributions_filter_tax_year(db):
    from app.services.scorp import list_distributions, record_distribution

    record_distribution(db, date(2026, 5, 1), "5000.00", 2026)
    record_distribution(db, date(2027, 1, 15), "3000.00", 2027)

    result = list_distributions(db, tax_year=2026)
    assert result["count"] == 1
    assert result["distributions"][0]["tax_year"] == 2026


# ---------------------------------------------------------------------------
# Health Insurance (SEHI)
# ---------------------------------------------------------------------------


def test_record_health_insurance_payment(db):
    from app.services.scorp import record_health_insurance_payment

    result = record_health_insurance_payment(db, "2026-04", "800.00", 2026)
    assert result["id"] is not None
    assert result["coverage_month"] == "2026-04"
    assert result["premium_amount"] == "800.00"


def test_record_health_insurance_payment_with_dates(db):
    from app.services.scorp import record_health_insurance_payment

    result = record_health_insurance_payment(
        db,
        "2026-04",
        "800.00",
        2026,
        business_to_personal_transfer_date=date(2026, 3, 28),
        provider_pay_date=date(2026, 4, 1),
        provider_confirmation_ref="INS-12345",
    )
    assert result["business_to_personal_transfer_date"] == "2026-03-28"
    assert result["provider_pay_date"] == "2026-04-01"
    assert result["provider_confirmation_ref"] == "INS-12345"


def test_record_health_insurance_payment_duplicate_month(db):
    from app.services.scorp import record_health_insurance_payment

    record_health_insurance_payment(db, "2026-04", "800.00", 2026)
    with pytest.raises(ValueError, match="already exists"):
        record_health_insurance_payment(db, "2026-04", "800.00", 2026)


def test_record_health_insurance_payment_invalid_month(db):
    from app.services.scorp import record_health_insurance_payment

    with pytest.raises(ValueError, match="expected YYYY-MM"):
        record_health_insurance_payment(db, "April 2026", "800.00", 2026)


def test_list_health_insurance_payments(db):
    from app.services.scorp import (
        list_health_insurance_payments,
        record_health_insurance_payment,
    )

    record_health_insurance_payment(db, "2026-04", "800.00", 2026)
    record_health_insurance_payment(db, "2026-05", "800.00", 2026)

    result = list_health_insurance_payments(db, tax_year=2026)
    assert result["count"] == 2
    assert result["total"] == 1600.00
    assert result["payments"][0]["coverage_month"] == "2026-04"


# ---------------------------------------------------------------------------
# Estimated Tax Payments
# ---------------------------------------------------------------------------


def test_record_estimated_tax_payment(db):
    from app.services.scorp import record_estimated_tax_payment

    result = record_estimated_tax_payment(
        db,
        "FEDERAL",
        2026,
        "Q1",
        date(2026, 4, 15),
        "5000.00",
        paid_date=date(2026, 4, 10),
    )
    assert result["id"] is not None
    assert result["jurisdiction"] == "FEDERAL"
    assert result["quarter"] == "Q1"
    assert result["amount"] == "5000.00"
    assert result["paid_date"] == "2026-04-10"


def test_record_estimated_tax_payment_invalid_jurisdiction(db):
    from app.services.scorp import record_estimated_tax_payment

    with pytest.raises(ValueError, match="Invalid jurisdiction"):
        record_estimated_tax_payment(db, "CA", 2026, "Q1", date(2026, 4, 15), "5000.00")


def test_record_estimated_tax_payment_invalid_quarter(db):
    from app.services.scorp import record_estimated_tax_payment

    with pytest.raises(ValueError, match="Invalid quarter"):
        record_estimated_tax_payment(db, "FEDERAL", 2026, "Q5", date(2026, 4, 15), "5000.00")


def test_list_estimated_tax_payments(db):
    from app.services.scorp import (
        list_estimated_tax_payments,
        record_estimated_tax_payment,
    )

    record_estimated_tax_payment(db, "FEDERAL", 2026, "Q1", date(2026, 4, 15), "5000.00")
    record_estimated_tax_payment(db, "IL", 2026, "Q1", date(2026, 4, 15), "1500.00")
    record_estimated_tax_payment(db, "FEDERAL", 2026, "Q2", date(2026, 6, 15), "5000.00")

    result = list_estimated_tax_payments(db, tax_year=2026)
    assert result["count"] == 3
    assert result["total"] == 11500.00
    assert result["by_jurisdiction"]["FEDERAL"] == 10000.00
    assert result["by_jurisdiction"]["IL"] == 1500.00


def test_list_estimated_tax_payments_filter_jurisdiction(db):
    from app.services.scorp import (
        list_estimated_tax_payments,
        record_estimated_tax_payment,
    )

    record_estimated_tax_payment(db, "FEDERAL", 2026, "Q1", date(2026, 4, 15), "5000.00")
    record_estimated_tax_payment(db, "IL", 2026, "Q1", date(2026, 4, 15), "1500.00")

    result = list_estimated_tax_payments(db, tax_year=2026, jurisdiction="IL")
    assert result["count"] == 1
    assert result["total"] == 1500.00
