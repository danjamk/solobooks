"""Unit tests for the time entry service."""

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
        "INSERT INTO project (id, client_id, name, billing_type) "
        "VALUES (1, 1, 'General', 'T_AND_M')"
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


def test_create_time_entry(db):
    from app.services.time import create_time_entry

    result = create_time_entry(
        db,
        date(2025, 3, 1),
        client_id=1,
        hours="4.5",
        details="API work",
        billable=True,
    )
    assert result["hours"] == 4.5
    assert result["client_name"] == "Acme Corp"
    assert result["details"] == "API work"
    assert result["billable"] == 1


def test_create_time_entry_with_project(db):
    from app.services.time import create_time_entry

    result = create_time_entry(
        db,
        date(2025, 3, 1),
        client_id=1,
        hours="2",
        project_id=1,
    )
    assert result["project_id"] == 1


def test_create_time_entry_bad_client(db):
    from app.services.time import create_time_entry

    with pytest.raises(ValueError, match="Client 999 not found"):
        create_time_entry(db, date(2025, 3, 1), client_id=999, hours="1")


def test_create_time_entry_wrong_project(db):
    from app.services.time import create_time_entry

    # Project 1 belongs to client 1, not client 2
    with pytest.raises(ValueError, match="Project 1 not found for client 2"):
        create_time_entry(db, date(2025, 3, 1), client_id=2, hours="1", project_id=1)


def test_list_time_entries_filters(db):
    from app.services.time import create_time_entry, list_time_entries

    create_time_entry(db, date(2025, 3, 1), 1, "4")
    create_time_entry(db, date(2025, 3, 5), 2, "3")
    create_time_entry(db, date(2025, 4, 1), 1, "2")

    # All entries
    all_entries = list_time_entries(db)
    assert len(all_entries) == 3

    # Filter by client
    client_1 = list_time_entries(db, client_id=1)
    assert len(client_1) == 2

    # Filter by date range
    march = list_time_entries(db, start=date(2025, 3, 1), end=date(2025, 3, 31))
    assert len(march) == 2


def test_update_time_entry(db):
    from app.services.time import create_time_entry, update_time_entry

    entry = create_time_entry(db, date(2025, 3, 1), 1, "4")
    updated = update_time_entry(db, entry["id"], hours="5", details="Changed")
    assert updated["hours"] == 5.0
    assert updated["details"] == "Changed"


def _create_invoice(db):
    """Helper: insert a dummy invoice for FK references."""
    cur = db.execute(
        "INSERT INTO invoice (invoice_number, client_id, consultant_id, "
        "billing_mode, invoice_date, total, status) "
        "VALUES ('TEST-001', 1, 1, 'T_AND_M', '2025-03-15', 0, 'DRAFT')"
    )
    db.commit()
    return cur.lastrowid


def test_update_invoiced_entry_rejected(db):
    from app.services.time import create_time_entry, update_time_entry

    entry = create_time_entry(db, date(2025, 3, 1), 1, "4")
    inv_id = _create_invoice(db)
    db.execute(
        "UPDATE time_entry SET invoice_id = ? WHERE id = ?",
        (inv_id, entry["id"]),
    )
    db.commit()

    with pytest.raises(ValueError, match="invoiced"):
        update_time_entry(db, entry["id"], hours="5")


def test_delete_time_entry(db):
    from app.services.time import create_time_entry, delete_time_entry, list_time_entries

    entry = create_time_entry(db, date(2025, 3, 1), 1, "4")
    delete_time_entry(db, entry["id"])
    assert len(list_time_entries(db)) == 0


def test_delete_invoiced_entry_rejected(db):
    from app.services.time import create_time_entry, delete_time_entry

    entry = create_time_entry(db, date(2025, 3, 1), 1, "4")
    inv_id = _create_invoice(db)
    db.execute(
        "UPDATE time_entry SET invoice_id = ? WHERE id = ?",
        (inv_id, entry["id"]),
    )
    db.commit()

    with pytest.raises(ValueError, match="invoiced"):
        delete_time_entry(db, entry["id"])
