"""Unit tests for the admin service."""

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

    yield conn
    conn.close()


@pytest.fixture()
def seeded_db(db):
    """DB with company and consultant already seeded."""
    db.execute(
        "INSERT INTO company (name, display_name, address, phone, email) "
        "VALUES ('Test Corp LLC', 'TC', '123 Main St', '555-0100', 'admin@testcorp.com')"
    )
    db.execute(
        "INSERT INTO consultant (id, name, email, address, phone) "
        "VALUES (1, 'Jane Smith', 'jane@test.com', '456 Oak Ave', '555-0200')"
    )
    db.commit()
    return db


# --- Company ---


def test_create_company(db):
    from app.services.admin import create_company

    result = create_company(db, "New Corp LLC", display_name="NC", email="hi@new.com")
    assert result["name"] == "New Corp LLC"
    assert result["display_name"] == "NC"
    assert result["email"] == "hi@new.com"


def test_create_company_duplicate(db):
    from app.services.admin import create_company

    create_company(db, "First Corp")
    with pytest.raises(ValueError, match="already exists"):
        create_company(db, "Second Corp")


def test_get_company(seeded_db):
    from app.services.admin import get_company

    result = get_company(seeded_db)
    assert result["name"] == "Test Corp LLC"
    assert result["display_name"] == "TC"
    assert result["address"] == "123 Main St"
    assert result["phone"] == "555-0100"
    assert result["email"] == "admin@testcorp.com"


def test_get_company_none(db):
    from app.services.admin import get_company

    assert get_company(db) is None


def test_update_company(seeded_db):
    from app.services.admin import update_company

    result = update_company(seeded_db, name="New Name LLC", phone="555-9999")
    assert result["name"] == "New Name LLC"
    assert result["phone"] == "555-9999"
    # Unchanged fields preserved
    assert result["display_name"] == "TC"
    assert result["email"] == "admin@testcorp.com"


def test_update_company_no_row(db):
    from app.services.admin import update_company

    with pytest.raises(ValueError, match="No company row"):
        update_company(db, name="Nope")


def test_update_company_ignores_unknown_fields(seeded_db):
    from app.services.admin import update_company

    result = update_company(seeded_db, name="Still TC", bogus_field="ignored")
    assert result["name"] == "Still TC"


# --- Consultant ---


def test_create_consultant(db):
    from app.services.admin import create_consultant

    result = create_consultant(db, "New Person", "new@test.com", phone="555-1234")
    assert result["name"] == "New Person"
    assert result["email"] == "new@test.com"
    assert result["phone"] == "555-1234"


def test_get_consultant(seeded_db):
    from app.services.admin import get_consultant

    result = get_consultant(seeded_db, 1)
    assert result["name"] == "Jane Smith"
    assert result["email"] == "jane@test.com"
    assert result["address"] == "456 Oak Ave"
    assert result["phone"] == "555-0200"


def test_get_consultant_not_found(db):
    from app.services.admin import get_consultant

    with pytest.raises(ValueError, match="not found"):
        get_consultant(db, 999)


def test_get_default_consultant(seeded_db):
    from app.services.admin import get_default_consultant

    result = get_default_consultant(seeded_db)
    assert result["name"] == "Jane Smith"


def test_get_default_consultant_none(db):
    from app.services.admin import get_default_consultant

    assert get_default_consultant(db) is None


def test_update_consultant(seeded_db):
    from app.services.admin import update_consultant

    result = update_consultant(seeded_db, 1, name="Janet Smith", phone="555-8888")
    assert result["name"] == "Janet Smith"
    assert result["phone"] == "555-8888"
    # Unchanged fields preserved
    assert result["email"] == "jane@test.com"


def test_update_consultant_not_found(db):
    from app.services.admin import update_consultant

    with pytest.raises(ValueError, match="not found"):
        update_consultant(db, 999, name="Ghost")


def test_update_consultant_ignores_unknown_fields(seeded_db):
    from app.services.admin import update_consultant

    result = update_consultant(seeded_db, 1, name="Jane S", fake="nope")
    assert result["name"] == "Jane S"
