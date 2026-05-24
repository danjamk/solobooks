"""Unit tests for the client service."""

from __future__ import annotations

import sqlite3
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
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (1, 1, '2025-01-01', 150)"
    )
    conn.commit()
    yield conn
    conn.close()


def test_list_clients(db):
    from app.services.clients import list_clients

    result = list_clients(db)
    assert len(result) == 1
    assert result[0]["name"] == "Acme Corp"
    assert result[0]["hourly_rate"] == 150


def test_list_clients_includes_inactive(db):
    from app.services.clients import list_clients

    db.execute("UPDATE client SET active = 0 WHERE id = 1")
    db.commit()

    assert len(list_clients(db, active_only=True)) == 0
    assert len(list_clients(db, active_only=False)) == 1


def test_get_client_detail(db):
    from app.services.clients import get_client_detail

    detail = get_client_detail(db, 1)
    assert detail["name"] == "Acme Corp"
    assert detail["current_rate"] == "150"
    assert len(detail["rate_history"]) == 1


def test_get_client_detail_not_found(db):
    from app.services.clients import get_client_detail

    with pytest.raises(ValueError, match="not found"):
        get_client_detail(db, 999)


def test_create_client(db):
    from app.services.clients import create_client

    result = create_client(
        db,
        "New Client",
        "NC",
        hourly_rate="200",
        default_terms="Net 45",
    )
    assert result["name"] == "New Client"
    assert result["current_rate"] == "200"
    assert result["default_terms"] == "Net 45"


def test_update_client_rate_change(db):
    from app.services.clients import get_client_detail, update_client

    update_client(db, 1, hourly_rate="175")
    detail = get_client_detail(db, 1)
    assert detail["current_rate"] == "175"
    # Rate history preserved
    assert len(detail["rate_history"]) == 2


def test_update_client_fields(db):
    from app.services.clients import update_client

    result = update_client(db, 1, default_terms="Net 45")
    assert result["default_terms"] == "Net 45"


def test_create_client_with_pdf_prefix(db):
    from app.services.clients import create_client

    result = create_client(
        db,
        "Prefixed Client",
        "PX",
        pdf_filename_prefix="My Invoice",
    )
    assert result["pdf_filename_prefix"] == "My Invoice"


def test_update_client_pdf_prefix(db):
    from app.services.clients import get_client_detail, update_client

    update_client(db, 1, pdf_filename_prefix="My Invoice")
    detail = get_client_detail(db, 1)
    assert detail["pdf_filename_prefix"] == "My Invoice"


def test_pdf_prefix_defaults_to_none(db):
    from app.services.clients import get_client_detail

    detail = get_client_detail(db, 1)
    assert detail["pdf_filename_prefix"] is None
