"""Unit tests for the payroll service."""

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


def _sample_args() -> dict:
    return dict(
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


def test_record_payroll_run(db):
    from app.services.payroll import record_payroll_run

    result = record_payroll_run(db, **_sample_args())
    assert result["id"] is not None
    assert result["gross_wages"] == "16000.00"
    assert result["tax_year"] == 2026
    assert result["pay_date"] == "2026-04-25"
    assert result["period_start"] == "2026-04-01"
    assert result["period_end"] == "2026-04-30"


def test_record_payroll_run_with_optionals(db):
    from app.services.payroll import record_payroll_run

    args = _sample_args()
    args["sehi_w2_amount"] = "800.00"
    args["provider_run_id"] = "run-123"
    args["notes"] = "April payroll"

    result = record_payroll_run(db, **args)
    assert result["sehi_w2_amount"] == "800.00"
    assert result["provider_run_id"] == "run-123"
    assert result["notes"] == "April payroll"


def test_record_payroll_run_duplicate_provider_id(db):
    from app.services.payroll import record_payroll_run

    args = _sample_args()
    args["provider_run_id"] = "run-123"
    record_payroll_run(db, **args)

    args["pay_date"] = date(2026, 5, 25)
    args["period_start"] = date(2026, 5, 1)
    args["period_end"] = date(2026, 5, 31)
    with pytest.raises(ValueError, match="already exists"):
        record_payroll_run(db, **args)


def test_record_payroll_run_invalid_period(db):
    from app.services.payroll import record_payroll_run

    args = _sample_args()
    args["period_start"] = date(2026, 4, 30)
    args["period_end"] = date(2026, 4, 1)
    with pytest.raises(ValueError, match="period_start must be"):
        record_payroll_run(db, **args)


def test_list_payroll_runs_all(db):
    from app.services.payroll import list_payroll_runs, record_payroll_run

    record_payroll_run(db, **_sample_args())
    may_args = _sample_args()
    may_args["pay_date"] = date(2026, 5, 25)
    may_args["period_start"] = date(2026, 5, 1)
    may_args["period_end"] = date(2026, 5, 31)
    record_payroll_run(db, **may_args)

    result = list_payroll_runs(db)
    assert len(result) == 2
    # Ordered by pay_date DESC
    assert result[0]["pay_date"] == "2026-05-25"
    assert result[1]["pay_date"] == "2026-04-25"


def test_list_payroll_runs_filter_tax_year(db):
    from app.services.payroll import list_payroll_runs, record_payroll_run

    record_payroll_run(db, **_sample_args())

    args_2027 = _sample_args()
    args_2027["pay_date"] = date(2027, 1, 25)
    args_2027["period_start"] = date(2027, 1, 1)
    args_2027["period_end"] = date(2027, 1, 31)
    args_2027["tax_year"] = 2027
    record_payroll_run(db, **args_2027)

    result = list_payroll_runs(db, tax_year=2026)
    assert len(result) == 1
    assert result[0]["tax_year"] == 2026


def test_list_payroll_runs_filter_date_range(db):
    from app.services.payroll import list_payroll_runs, record_payroll_run

    record_payroll_run(db, **_sample_args())
    may_args = _sample_args()
    may_args["pay_date"] = date(2026, 5, 25)
    may_args["period_start"] = date(2026, 5, 1)
    may_args["period_end"] = date(2026, 5, 31)
    record_payroll_run(db, **may_args)

    result = list_payroll_runs(db, period_start=date(2026, 5, 1), period_end=date(2026, 5, 31))
    assert len(result) == 1
    assert result[0]["pay_date"] == "2026-05-25"


def test_get_payroll_run(db):
    from app.services.payroll import get_payroll_run, record_payroll_run

    created = record_payroll_run(db, **_sample_args())
    result = get_payroll_run(db, created["id"])
    assert result["id"] == created["id"]
    assert result["gross_wages"] == "16000.00"


def test_get_payroll_run_not_found(db):
    from app.services.payroll import get_payroll_run

    with pytest.raises(ValueError, match="not found"):
        get_payroll_run(db, 999)
