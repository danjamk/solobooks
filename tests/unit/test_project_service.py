"""Unit tests for the project service."""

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
    conn.commit()
    yield conn
    conn.close()


def test_create_project(db):
    from app.services.projects import create_project

    result = create_project(db, client_id=1, name="Mobile App")
    assert result["name"] == "Mobile App"
    assert result["billing_type"] == "T_AND_M"
    assert result["client_name"] == "Acme Corp"
    assert result["active"] == 1


def test_create_fixed_bid_project(db):
    from app.services.projects import create_project

    result = create_project(
        db,
        client_id=1,
        name="Website Redesign",
        billing_type="FIXED_BID",
        quoted_amount="25000",
    )
    assert result["billing_type"] == "FIXED_BID"
    assert float(result["quoted_amount"]) == 25000


def test_create_project_bad_billing_type(db):
    from app.services.projects import create_project

    with pytest.raises(ValueError, match="Invalid billing_type"):
        create_project(db, client_id=1, name="Bad", billing_type="HOURLY")


def test_create_project_bad_client(db):
    from app.services.projects import create_project

    with pytest.raises(ValueError, match="Client 999 not found"):
        create_project(db, client_id=999, name="Bad")


def test_list_projects(db):
    from app.services.projects import create_project, list_projects

    create_project(db, 1, "Project A")
    create_project(db, 1, "Project B")

    result = list_projects(db)
    assert len(result) == 2


def test_list_projects_active_filter(db):
    from app.services.projects import create_project, list_projects, update_project

    p = create_project(db, 1, "Active")
    create_project(db, 1, "Inactive")
    update_project(db, p["id"] + 1, active=False)

    assert len(list_projects(db, active_only=True)) == 1
    assert len(list_projects(db, active_only=False)) == 2


def test_update_project(db):
    from app.services.projects import create_project, update_project

    p = create_project(db, 1, "Old Name")
    updated = update_project(db, p["id"], name="New Name")
    assert updated["name"] == "New Name"
