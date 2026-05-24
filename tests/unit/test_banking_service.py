"""Unit tests for the banking service."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

SAMPLE_CSV = """\
Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
CREDIT,04/03/2026,"ORIG CO NAME:Acme Corp ORIG ID:9138864001",2850.00,ACH_CREDIT,42917.26,,
DEBIT,04/03/2026,"TST*THE CORNER CAFE Anytown USA 04/03",-48.62,DEBIT_CARD,42868.64,,
DEBIT,04/22/2026,"ORIG CO NAME:PAYCHEX CO ENTRY DESCR:NET 511864",-10544.70,MISC_DEBIT,49909.91,,
DEBIT,04/22/2026,"ORIG CO NAME:PAYCHEX CO ENTRY DESCR:TAX 511871",-7173.74,MISC_DEBIT,42736.17,,
DEBIT,04/24/2026,"Online Transfer to CHK ...1978",-3000.00,ACCT_XFER,37634.36,,
"""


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


@pytest.fixture()
def csv_file(tmp_path):
    """Write sample CSV to temp directory."""
    path = tmp_path / "chase_test.csv"
    path.write_text(SAMPLE_CSV, encoding="utf-8")
    return str(path)


def test_import_bank_transactions(db, csv_file):
    from app.services.banking import import_bank_transactions

    result = import_bank_transactions(db, csv_file)
    assert result["imported_count"] == 5
    assert result["skipped_count"] == 0
    assert result["source"] == "chase_test.csv"
    assert len(result["transactions"]) == 5


def test_import_dedup_on_reimport(db, csv_file):
    from app.services.banking import import_bank_transactions

    result1 = import_bank_transactions(db, csv_file)
    assert result1["imported_count"] == 5

    result2 = import_bank_transactions(db, csv_file)
    assert result2["imported_count"] == 0
    assert result2["skipped_count"] == 5


def test_import_csv_content(db):
    from app.services.banking import import_bank_transactions_csv

    result = import_bank_transactions_csv(db, SAMPLE_CSV, source_name="test.csv")
    assert result["imported_count"] == 5
    assert result["skipped_count"] == 0
    assert result["source"] == "test.csv"
    assert len(result["transactions"]) == 5


def test_import_csv_content_dedup(db):
    from app.services.banking import import_bank_transactions_csv

    import_bank_transactions_csv(db, SAMPLE_CSV)
    result = import_bank_transactions_csv(db, SAMPLE_CSV)
    assert result["imported_count"] == 0
    assert result["skipped_count"] == 5


def test_import_csv_content_dedup_with_file(db, csv_file):
    """CSV content and file import share the same dedup."""
    from app.services.banking import import_bank_transactions, import_bank_transactions_csv

    import_bank_transactions(db, csv_file)
    result = import_bank_transactions_csv(db, SAMPLE_CSV)
    assert result["imported_count"] == 0
    assert result["skipped_count"] == 5


def test_import_file_not_found(db):
    from app.services.banking import import_bank_transactions

    with pytest.raises(ValueError, match="File not found"):
        import_bank_transactions(db, "/nonexistent/file.csv")


def test_import_parses_dates_and_amounts(db, csv_file):
    from app.services.banking import import_bank_transactions

    result = import_bank_transactions(db, csv_file)
    txns = sorted(result["transactions"], key=lambda t: t["posted_date"])

    # First transaction is the Acme credit on 04/03
    credit = [t for t in txns if float(t["amount"]) == 2850.00][0]
    assert credit["posted_date"] == "2026-04-03"
    assert credit["bank_type"] == "ACH_CREDIT"
    assert credit["tax_year"] == 2026

    # Paychex net pay debit
    payroll_net = [t for t in txns if float(t["amount"]) == -10544.70][0]
    assert payroll_net["posted_date"] == "2026-04-22"
    assert payroll_net["bank_type"] == "MISC_DEBIT"


def test_list_bank_transactions_all(db, csv_file):
    from app.services.banking import import_bank_transactions, list_bank_transactions

    import_bank_transactions(db, csv_file)
    result = list_bank_transactions(db)
    assert len(result) == 5


def test_list_bank_transactions_by_month(db, csv_file):
    from app.services.banking import import_bank_transactions, list_bank_transactions

    import_bank_transactions(db, csv_file)
    # All sample data is April 2026
    result = list_bank_transactions(db, month="2026-04")
    assert len(result) == 5

    result = list_bank_transactions(db, month="2026-03")
    assert len(result) == 0


def test_list_bank_transactions_unreconciled(db, csv_file):
    from app.services.banking import (
        categorize_bank_transaction,
        import_bank_transactions,
        list_bank_transactions,
    )

    import_bank_transactions(db, csv_file)
    txns = list_bank_transactions(db)
    categorize_bank_transaction(db, txns[0]["id"], "income")

    unreconciled = list_bank_transactions(db, unreconciled_only=True)
    assert len(unreconciled) == 4


def test_categorize_bank_transaction(db, csv_file):
    from app.services.banking import categorize_bank_transaction, import_bank_transactions

    import_bank_transactions(db, csv_file)
    txns = db.execute("SELECT id FROM bank_transaction LIMIT 1").fetchone()

    result = categorize_bank_transaction(
        db,
        txns["id"],
        "payroll",
        matched_entity_type="payroll_run",
        matched_entity_id=1,
        notes="April payroll net pay",
    )
    assert result["confirmed_category"] == "payroll"
    assert result["matched_entity_type"] == "payroll_run"
    assert result["matched_entity_id"] == 1
    assert result["notes"] == "April payroll net pay"


def test_categorize_bank_transaction_not_found(db):
    from app.services.banking import categorize_bank_transaction

    with pytest.raises(ValueError, match="not found"):
        categorize_bank_transaction(db, 999, "test")


def test_categorize_invalid_entity_type(db, csv_file):
    from app.services.banking import categorize_bank_transaction, import_bank_transactions

    import_bank_transactions(db, csv_file)
    txns = db.execute("SELECT id FROM bank_transaction LIMIT 1").fetchone()

    with pytest.raises(ValueError, match="Invalid matched_entity_type"):
        categorize_bank_transaction(db, txns["id"], "test", matched_entity_type="bogus")


def test_batch_categorize_bank_transactions(db, csv_file):
    from app.services.banking import batch_categorize_bank_transactions, import_bank_transactions

    import_bank_transactions(db, csv_file)
    txns = db.execute("SELECT id FROM bank_transaction ORDER BY id LIMIT 3").fetchall()
    ids = [r["id"] for r in txns]

    categorizations = [
        {
            "transaction_id": ids[0],
            "category": "payroll",
            "matched_entity_type": "payroll_run",
            "matched_entity_id": 1,
        },
        {"transaction_id": ids[1], "category": "software", "notes": "Claude subscription"},
        {
            "transaction_id": ids[2],
            "category": "distribution",
            "matched_entity_type": "distribution",
            "matched_entity_id": 2,
        },
    ]
    results = batch_categorize_bank_transactions(db, categorizations)
    assert len(results) == 3
    by_id = {r["id"]: r for r in results}
    assert by_id[ids[0]]["confirmed_category"] == "payroll"
    assert by_id[ids[0]]["matched_entity_type"] == "payroll_run"
    assert by_id[ids[1]]["confirmed_category"] == "software"
    assert by_id[ids[1]]["notes"] == "Claude subscription"
    assert by_id[ids[2]]["confirmed_category"] == "distribution"


def test_batch_categorize_not_found_rolls_back(db, csv_file):
    from app.services.banking import batch_categorize_bank_transactions, import_bank_transactions

    import_bank_transactions(db, csv_file)
    txns = db.execute("SELECT id FROM bank_transaction LIMIT 1").fetchone()

    categorizations = [
        {"transaction_id": txns["id"], "category": "payroll"},
        {"transaction_id": 99999, "category": "bogus"},
    ]
    with pytest.raises(ValueError, match="not found"):
        batch_categorize_bank_transactions(db, categorizations)

    # First transaction should NOT have been updated (all-or-nothing)
    row = db.execute(
        "SELECT confirmed_category FROM bank_transaction WHERE id = ?",
        (txns["id"],),
    ).fetchone()
    assert row["confirmed_category"] is None


def test_batch_categorize_empty_list(db):
    from app.services.banking import batch_categorize_bank_transactions

    with pytest.raises(ValueError, match="must not be empty"):
        batch_categorize_bank_transactions(db, [])


def test_batch_categorize_invalid_entity_type(db, csv_file):
    from app.services.banking import batch_categorize_bank_transactions, import_bank_transactions

    import_bank_transactions(db, csv_file)
    txns = db.execute("SELECT id FROM bank_transaction LIMIT 1").fetchone()

    with pytest.raises(ValueError, match="Invalid matched_entity_type"):
        batch_categorize_bank_transactions(
            db, [{"transaction_id": txns["id"], "category": "test", "matched_entity_type": "bogus"}]
        )


def test_get_unreconciled_bank_transactions(db, csv_file):
    from app.services.banking import (
        get_unreconciled_bank_transactions,
        import_bank_transactions,
    )

    import_bank_transactions(db, csv_file)
    result = get_unreconciled_bank_transactions(db)
    assert result["count"] == 5
    assert result["total_credits"] == 2850.00
    assert result["total_debits"] == pytest.approx(-20767.06, abs=0.01)


def test_create_expense_from_bank_transaction(db, csv_file):
    from app.services.banking import (
        create_expense_from_bank_transaction,
        import_bank_transactions,
    )

    # Need a consultant for expense creation
    db.execute("INSERT INTO consultant (id, name, email) VALUES (1, 'Alex', 'alex@test.com')")
    db.commit()

    import_bank_transactions(db, csv_file)
    # Restaurant charge, -48.62
    txn = db.execute(
        "SELECT id FROM bank_transaction WHERE description LIKE '%CORNER CAFE%'"
    ).fetchone()

    result = create_expense_from_bank_transaction(db, txn["id"], "meals", vendor="The Corner Cafe")

    expense = result["expense"]
    assert float(expense["amount"]) == 48.62  # abs value
    assert expense["category"] == "meals"
    assert expense["vendor"] == "The Corner Cafe"
    assert expense["incurred_date"] == "2026-04-03"

    bt = result["bank_transaction"]
    assert bt["confirmed_category"] == "meals"
    assert bt["matched_entity_type"] == "expense"
    assert bt["matched_entity_id"] == expense["id"]


def test_create_expense_from_already_categorized(db, csv_file):
    from app.services.banking import (
        categorize_bank_transaction,
        create_expense_from_bank_transaction,
        import_bank_transactions,
    )

    db.execute("INSERT INTO consultant (id, name, email) VALUES (1, 'Alex', 'alex@test.com')")
    db.commit()

    import_bank_transactions(db, csv_file)
    txn = db.execute("SELECT id FROM bank_transaction LIMIT 1").fetchone()
    categorize_bank_transaction(db, txn["id"], "income")

    with pytest.raises(ValueError, match="already categorized"):
        create_expense_from_bank_transaction(db, txn["id"], "software")


def test_get_unreconciled_by_month(db, csv_file):
    from app.services.banking import get_unreconciled_bank_transactions, import_bank_transactions

    import_bank_transactions(db, csv_file)
    result = get_unreconciled_bank_transactions(db, month="2026-03")
    assert result["count"] == 0


# --- Auto-categorization rules ---


def test_auto_categorize_on_import(db, csv_file):
    """Import populates suggested_category from rules."""
    from app.services.banking import import_bank_transactions

    result = import_bank_transactions(db, csv_file)
    txns = result["transactions"]
    by_desc = {t["description"]: t for t in txns}

    # PAYCHEX NET → payroll
    payroll_net = by_desc["ORIG CO NAME:PAYCHEX CO ENTRY DESCR:NET 511864"]
    assert payroll_net["suggested_category"] == "payroll"

    # PAYCHEX TAX → payroll
    payroll_tax = by_desc["ORIG CO NAME:PAYCHEX CO ENTRY DESCR:TAX 511871"]
    assert payroll_tax["suggested_category"] == "payroll"

    # Online Transfer to CHK → distribution
    transfer = by_desc["Online Transfer to CHK ...1978"]
    assert transfer["suggested_category"] == "distribution"

    # No rule match → None
    restaurant = by_desc["TST*THE CORNER CAFE Anytown USA 04/03"]
    assert restaurant["suggested_category"] is None


def test_auto_categorize_csv_content(db):
    """CSV content import also applies rules."""
    from app.services.banking import import_bank_transactions_csv

    csv_data = (
        "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
        'DEBIT,05/01/2026,"CLAUDE.AI SUBSCRIPTION",-20.00,DEBIT_CARD,1000.00,,\n'
        'DEBIT,05/01/2026,"IRS USATAXPYMT",-5000.00,MISC_DEBIT,900.00,,\n'
    )
    result = import_bank_transactions_csv(db, csv_data)
    txns = result["transactions"]
    by_desc = {t["description"]: t for t in txns}

    assert by_desc["CLAUDE.AI SUBSCRIPTION"]["suggested_category"] == "software"
    assert by_desc["IRS USATAXPYMT"]["suggested_category"] == "estimated_tax"


def test_list_auto_categorize_rules():
    from app.services.banking import list_auto_categorize_rules

    rules = list_auto_categorize_rules()
    assert len(rules) > 10
    assert all("pattern" in r and "category" in r for r in rules)


def test_suggest_categories(db, csv_file):
    from app.services.banking import import_bank_transactions, suggest_categories

    import_bank_transactions(db, csv_file)
    suggestions = suggest_categories(db)
    # PAYCHEX NET, PAYCHEX TAX, Online Transfer to CHK should match
    assert len(suggestions) == 3
    categories = {s["suggested_category"] for s in suggestions}
    assert "payroll" in categories
    assert "distribution" in categories
