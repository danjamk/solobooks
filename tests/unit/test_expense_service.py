"""Unit tests for the expense service."""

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


def test_create_expense(db):
    from app.services.expenses import create_expense

    result = create_expense(
        db,
        date(2025, 3, 15),
        "49.99",
        vendor="AWS",
        category="software",
    )
    assert float(result["amount"]) == 49.99
    assert result["vendor"] == "AWS"
    assert result["category"] == "software"
    assert result["billable"] == 0
    assert result["payment_source"] == "BUSINESS"


def test_create_personal_expense(db):
    from app.services.expenses import create_expense

    result = create_expense(
        db,
        date(2025, 3, 15),
        "25.00",
        vendor="Starbucks",
        category="meals",
        payment_source="PERSONAL",
    )
    assert result["payment_source"] == "PERSONAL"
    assert result["reimbursed_date"] is None


def test_create_expense_invalid_payment_source(db):
    from app.services.expenses import create_expense

    with pytest.raises(ValueError, match="Invalid payment_source"):
        create_expense(
            db,
            date(2025, 3, 15),
            "10.00",
            payment_source="CREDIT_CARD",
        )


def test_create_billable_expense(db):
    from app.services.expenses import create_expense

    result = create_expense(
        db,
        date(2025, 3, 15),
        "100.00",
        client_id=1,
        billable=True,
    )
    assert result["billable"] == 1
    assert result["client_name"] == "Acme Corp"


def test_list_expenses_filters(db):
    from app.services.expenses import create_expense, list_expenses

    create_expense(db, date(2025, 3, 1), "50", client_id=1, billable=True)
    create_expense(db, date(2025, 3, 15), "30", billable=False)
    create_expense(db, date(2025, 4, 1), "20")

    assert len(list_expenses(db)) == 3
    assert len(list_expenses(db, client_id=1)) == 1
    assert len(list_expenses(db, billable="yes")) == 1
    assert len(list_expenses(db, start=date(2025, 3, 1), end=date(2025, 3, 31))) == 2


def test_list_expenses_filter_payment_source(db):
    from app.services.expenses import create_expense, list_expenses

    create_expense(db, date(2025, 3, 1), "50", payment_source="BUSINESS")
    create_expense(db, date(2025, 3, 2), "30", payment_source="PERSONAL")
    create_expense(db, date(2025, 3, 3), "20", payment_source="BUSINESS")

    assert len(list_expenses(db, payment_source="BUSINESS")) == 2
    assert len(list_expenses(db, payment_source="PERSONAL")) == 1
    assert len(list_expenses(db, payment_source="all")) == 3


def test_list_expenses_filter_category(db):
    from app.services.expenses import create_expense, list_expenses

    create_expense(db, date(2025, 3, 1), "50", category="software")
    create_expense(db, date(2025, 3, 2), "30", category="travel")
    create_expense(db, date(2025, 3, 3), "20", category="software")

    assert len(list_expenses(db, category="software")) == 2
    assert len(list_expenses(db, category="travel")) == 1


def test_update_expense(db):
    from app.services.expenses import create_expense, update_expense

    exp = create_expense(db, date(2025, 3, 1), "50", vendor="AWS")
    updated = update_expense(db, exp["id"], vendor="GCP", amount="75")
    assert updated["vendor"] == "GCP"
    assert float(updated["amount"]) == 75.0


def test_update_payment_source(db):
    from app.services.expenses import create_expense, update_expense

    exp = create_expense(db, date(2025, 3, 1), "50", payment_source="BUSINESS")
    updated = update_expense(db, exp["id"], payment_source="PERSONAL")
    assert updated["payment_source"] == "PERSONAL"


def test_update_invalid_payment_source(db):
    from app.services.expenses import create_expense, update_expense

    exp = create_expense(db, date(2025, 3, 1), "50")
    with pytest.raises(ValueError, match="Invalid payment_source"):
        update_expense(db, exp["id"], payment_source="VENMO")


def test_mark_reimbursed(db):
    from app.services.expenses import create_expense, mark_reimbursed

    exp = create_expense(db, date(2025, 3, 1), "50", payment_source="PERSONAL")
    result = mark_reimbursed(db, exp["id"], date(2025, 3, 15))
    assert result["reimbursed_date"] == "2025-03-15"


def test_mark_reimbursed_defaults_to_today(db):
    from app.services.expenses import create_expense, mark_reimbursed

    exp = create_expense(db, date(2025, 3, 1), "50", payment_source="PERSONAL")
    result = mark_reimbursed(db, exp["id"])
    assert result["reimbursed_date"] == date.today().isoformat()


def test_mark_reimbursed_rejects_business(db):
    from app.services.expenses import create_expense, mark_reimbursed

    exp = create_expense(db, date(2025, 3, 1), "50", payment_source="BUSINESS")
    with pytest.raises(ValueError, match="BUSINESS"):
        mark_reimbursed(db, exp["id"])


def _create_invoice(db):
    """Helper: insert a dummy invoice for FK references."""
    db.execute(
        "INSERT INTO consultant (id, name, email) "
        "VALUES (1, 'Alex', 'alex@test.com') "
        "ON CONFLICT(id) DO NOTHING"
    )
    cur = db.execute(
        "INSERT INTO invoice (invoice_number, client_id, consultant_id, "
        "billing_mode, invoice_date, total, status) "
        "VALUES ('TEST-001', 1, 1, 'T_AND_M', '2025-03-15', 0, 'DRAFT')"
    )
    db.commit()
    return cur.lastrowid


def test_update_invoiced_expense_rejected(db):
    from app.services.expenses import create_expense, update_expense

    exp = create_expense(db, date(2025, 3, 1), "50")
    inv_id = _create_invoice(db)
    db.execute("UPDATE expense SET invoice_id = ? WHERE id = ?", (inv_id, exp["id"]))
    db.commit()

    with pytest.raises(ValueError, match="invoiced"):
        update_expense(db, exp["id"], amount="75")


def test_delete_expense(db):
    from app.services.expenses import create_expense, delete_expense, list_expenses

    exp = create_expense(db, date(2025, 3, 1), "50")
    delete_expense(db, exp["id"])
    assert len(list_expenses(db)) == 0


def test_delete_invoiced_expense_rejected(db):
    from app.services.expenses import create_expense, delete_expense

    exp = create_expense(db, date(2025, 3, 1), "50")
    inv_id = _create_invoice(db)
    db.execute("UPDATE expense SET invoice_id = ? WHERE id = ?", (inv_id, exp["id"]))
    db.commit()

    with pytest.raises(ValueError, match="invoiced"):
        delete_expense(db, exp["id"])
