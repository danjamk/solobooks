"""Banking service — import and categorize bank transactions.

Service functions are the source of truth for logic. Routes and MCP
tools are thin adapters.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

# Valid entity types for matching
MATCHED_ENTITY_TYPES = [
    "payroll_run",
    "distribution",
    "expense",
    "health_insurance_payment",
    "estimated_tax_payment",
    "invoice",
    "transfer",
    "other",
]

# Auto-categorization rules applied during import.
# Each rule: (regex_pattern, category, matched_entity_type_or_None)
# First match wins. Patterns are case-insensitive against description.
AUTO_CATEGORIZE_RULES: list[tuple[str, str, str | None]] = [
    (r"GUSTO|ADP|PAYCHEX|JUSTWORKS|RIPPLING", "payroll", "payroll_run"),
    (r"Online Transfer to CHK", "distribution", "distribution"),
    (r"Online Transfer from CHK", "transfer", "transfer"),
    (r"IRS.*USATAXPYMT", "estimated_tax", "estimated_tax_payment"),
    (r"IL DEPT OF REVEN", "estimated_tax", "estimated_tax_payment"),
    (r"CLAUDE\.AI", "software", "expense"),
    (r"OPENAI", "software", "expense"),
    (r"GITHUB", "software", "expense"),
    (r"AMAZON WEB SERVICES|AWS", "hosting", "expense"),
    (
        r"BLUE CROSS|BCBS|HEALTH INSURANCE|AETNA|CIGNA|UNITED HEALTH",
        "health_insurance",
        "health_insurance_payment",
    ),
    (r"Zelle payment from", "income", "invoice"),
    (r"Online Transfer to SAV", "transfer", "transfer"),
]


def _suggest_category(description: str) -> tuple[str, str | None] | None:
    """Match description against auto-categorization rules.

    Returns (category, matched_entity_type) or None if no match.
    """
    for pattern, category, entity_type in AUTO_CATEGORIZE_RULES:
        if re.search(pattern, description, re.IGNORECASE):
            return (category, entity_type)
    return None


def list_auto_categorize_rules() -> list[dict]:
    """Return the current auto-categorization rule set."""
    return [
        {"pattern": pattern, "category": category, "matched_entity_type": entity_type}
        for pattern, category, entity_type in AUTO_CATEGORIZE_RULES
    ]


def suggest_categories(
    conn: sqlite3.Connection,
    transaction_ids: list[int] | None = None,
) -> list[dict]:
    """Run auto-categorization rules against uncategorized transactions.

    If transaction_ids provided, only check those. Otherwise checks all
    transactions with no confirmed_category.
    Returns list of suggestions (does NOT write to DB).
    """
    _ensure_row_factory(conn)

    if transaction_ids:
        placeholders = ",".join("?" * len(transaction_ids))
        rows = conn.execute(
            f"SELECT id, description FROM bank_transaction WHERE id IN ({placeholders})",
            transaction_ids,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, description FROM bank_transaction WHERE confirmed_category IS NULL"
        ).fetchall()

    suggestions = []
    for row in rows:
        result = _suggest_category(row["description"])
        if result:
            suggestions.append(
                {
                    "transaction_id": row["id"],
                    "suggested_category": result[0],
                    "matched_entity_type": result[1],
                }
            )
    return suggestions


def _ensure_row_factory(conn: sqlite3.Connection) -> None:
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row


def _row_hash(posted_date: str, amount: str, description: str) -> str:
    """Deterministic hash for dedup across re-imports."""
    raw = f"{posted_date}|{amount}|{description}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _parse_chase_date(date_str: str) -> date:
    """Parse Chase MM/DD/YYYY date format."""
    return datetime.strptime(date_str.strip(), "%m/%d/%Y").date()


def _import_from_reader(
    conn: sqlite3.Connection,
    reader: csv.DictReader,
    source_name: str,
) -> dict:
    """Core import logic shared by file-based and content-based imports."""
    imported = []
    skipped = 0

    for row in reader:
        posted_date_str = row["Posting Date"].strip()
        amount_str = row["Amount"].strip()
        description = row["Description"].strip().strip('"')
        bank_type = row.get("Type", "").strip() or None
        balance = row.get("Balance", "").strip() or None
        check_or_slip = row.get("Check or Slip #", "").strip() or None

        posted_date = _parse_chase_date(posted_date_str)
        tax_year = posted_date.year

        row_hash = _row_hash(posted_date.isoformat(), amount_str, description)

        existing = conn.execute(
            "SELECT id FROM bank_transaction WHERE import_hash = ?",
            (row_hash,),
        ).fetchone()
        if existing:
            skipped += 1
            continue

        suggestion = _suggest_category(description)
        suggested_cat = suggestion[0] if suggestion else None

        cur = conn.execute(
            "INSERT INTO bank_transaction "
            "(posted_date, amount, description, bank_type, balance, "
            " check_or_slip, tax_year, import_file, import_hash, suggested_category) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                posted_date.isoformat(),
                amount_str,
                description,
                bank_type,
                balance,
                check_or_slip,
                tax_year,
                source_name,
                row_hash,
                suggested_cat,
            ),
        )
        imported.append(cur.lastrowid)

    conn.commit()

    if imported:
        placeholders = ",".join("?" for _ in imported)
        rows = conn.execute(
            f"SELECT * FROM bank_transaction WHERE id IN ({placeholders}) "
            "ORDER BY posted_date DESC, id DESC",
            imported,
        ).fetchall()
        transactions = [dict(r) for r in rows]
    else:
        transactions = []

    return {
        "imported_count": len(imported),
        "skipped_count": skipped,
        "source": source_name,
        "transactions": transactions,
    }


def import_bank_transactions(
    conn: sqlite3.Connection,
    file_path: str,
) -> dict:
    """Import transactions from a Chase CSV file on disk."""
    _ensure_row_factory(conn)
    path = Path(file_path)
    if not path.exists():
        raise ValueError(f"File not found: {file_path}")

    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return _import_from_reader(conn, reader, path.name)


def import_bank_transactions_csv(
    conn: sqlite3.Connection,
    csv_content: str,
    *,
    source_name: str = "paste",
) -> dict:
    """Import transactions from Chase CSV content passed as a string.

    Use this when the CSV is uploaded/pasted in Claude rather than
    sitting on the local filesystem.
    """
    _ensure_row_factory(conn)
    f = io.StringIO(csv_content)
    reader = csv.DictReader(f)
    return _import_from_reader(conn, reader, source_name)


def list_bank_transactions(
    conn: sqlite3.Connection,
    *,
    month: str | None = None,
    unreconciled_only: bool = False,
    tax_year: int | None = None,
) -> list[dict]:
    """List bank transactions with optional filters.

    month: YYYY-MM format to filter by posting month.
    """
    _ensure_row_factory(conn)
    conditions: list[str] = []
    params: list = []

    if month:
        conditions.append("posted_date LIKE ?")
        params.append(f"{month}%")
    if unreconciled_only:
        conditions.append("confirmed_category IS NULL")
    if tax_year is not None:
        conditions.append("tax_year = ?")
        params.append(tax_year)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    rows = conn.execute(
        f"SELECT * FROM bank_transaction {where} ORDER BY posted_date DESC, id DESC",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def categorize_bank_transaction(
    conn: sqlite3.Connection,
    transaction_id: int,
    category: str,
    *,
    matched_entity_type: str | None = None,
    matched_entity_id: int | None = None,
    notes: str | None = None,
) -> dict:
    """Set confirmed category and optional entity match on a transaction."""
    _ensure_row_factory(conn)

    existing = conn.execute(
        "SELECT * FROM bank_transaction WHERE id = ?", (transaction_id,)
    ).fetchone()
    if not existing:
        raise ValueError(f"Bank transaction {transaction_id} not found")

    if matched_entity_type and matched_entity_type not in MATCHED_ENTITY_TYPES:
        raise ValueError(
            f"Invalid matched_entity_type '{matched_entity_type}' — "
            f"must be one of {MATCHED_ENTITY_TYPES}"
        )

    updates = ["confirmed_category = ?", "updated_at = datetime('now')"]
    params: list = [category]

    if matched_entity_type is not None:
        updates.append("matched_entity_type = ?")
        params.append(matched_entity_type)
    if matched_entity_id is not None:
        updates.append("matched_entity_id = ?")
        params.append(matched_entity_id)
    if notes is not None:
        updates.append("notes = ?")
        params.append(notes)

    params.append(transaction_id)
    conn.execute(
        f"UPDATE bank_transaction SET {', '.join(updates)} WHERE id = ?",
        params,
    )
    conn.commit()

    row = conn.execute("SELECT * FROM bank_transaction WHERE id = ?", (transaction_id,)).fetchone()
    return dict(row)


def batch_categorize_bank_transactions(
    conn: sqlite3.Connection,
    categorizations: list[dict],
) -> list[dict]:
    """Categorize multiple bank transactions in one call (all-or-nothing).

    Each item in categorizations must have:
      - transaction_id (int)
      - category (str)
    Optional keys: matched_entity_type, matched_entity_id, notes
    """
    _ensure_row_factory(conn)

    if not categorizations:
        raise ValueError("categorizations list must not be empty")

    # Validate all transaction IDs exist before applying any
    ids = [c["transaction_id"] for c in categorizations]
    placeholders = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT id FROM bank_transaction WHERE id IN ({placeholders})", ids
    ).fetchall()
    found_ids = {r["id"] for r in rows}
    missing = [tid for tid in ids if tid not in found_ids]
    if missing:
        raise ValueError(f"Bank transaction(s) not found: {missing}")

    # Validate entity types upfront
    for c in categorizations:
        entity_type = c.get("matched_entity_type")
        if entity_type and entity_type not in MATCHED_ENTITY_TYPES:
            raise ValueError(
                f"Invalid matched_entity_type '{entity_type}' — "
                f"must be one of {MATCHED_ENTITY_TYPES}"
            )

    # Apply all categorizations
    for c in categorizations:
        updates = ["confirmed_category = ?", "updated_at = datetime('now')"]
        params: list = [c["category"]]

        if c.get("matched_entity_type") is not None:
            updates.append("matched_entity_type = ?")
            params.append(c["matched_entity_type"])
        if c.get("matched_entity_id") is not None:
            updates.append("matched_entity_id = ?")
            params.append(c["matched_entity_id"])
        if c.get("notes") is not None:
            updates.append("notes = ?")
            params.append(c["notes"])

        params.append(c["transaction_id"])
        conn.execute(
            f"UPDATE bank_transaction SET {', '.join(updates)} WHERE id = ?",
            params,
        )

    conn.commit()

    # Fetch all updated rows
    rows = conn.execute(
        f"SELECT * FROM bank_transaction WHERE id IN ({placeholders})", ids
    ).fetchall()
    return [dict(r) for r in rows]


def create_expense_from_bank_transaction(
    conn: sqlite3.Connection,
    transaction_id: int,
    category: str,
    *,
    vendor: str | None = None,
    client_id: int | None = None,
    project_id: int | None = None,
    billable: bool = False,
    payment_source: str = "BUSINESS",
    notes: str | None = None,
) -> dict:
    """Create an expense from a bank transaction and link them.

    Pulls date and amount from the bank transaction, creates the expense,
    then categorizes the bank transaction with a link to the new expense.
    """
    from .expenses import create_expense

    _ensure_row_factory(conn)

    txn = conn.execute("SELECT * FROM bank_transaction WHERE id = ?", (transaction_id,)).fetchone()
    if not txn:
        raise ValueError(f"Bank transaction {transaction_id} not found")
    if txn["confirmed_category"]:
        raise ValueError(
            f"Bank transaction {transaction_id} already categorized "
            f"as '{txn['confirmed_category']}'"
        )

    amount = abs(float(txn["amount"]))
    expense = create_expense(
        conn,
        incurred_date=date.fromisoformat(txn["posted_date"]),
        amount=str(amount),
        vendor=vendor,
        category=category,
        client_id=client_id,
        project_id=project_id,
        billable=billable,
        payment_source=payment_source,
        notes=notes,
    )

    categorize_bank_transaction(
        conn,
        transaction_id,
        category,
        matched_entity_type="expense",
        matched_entity_id=expense["id"],
    )

    # Re-fetch the bank transaction to get updated state
    updated_txn = conn.execute(
        "SELECT * FROM bank_transaction WHERE id = ?", (transaction_id,)
    ).fetchone()

    return {
        "expense": expense,
        "bank_transaction": dict(updated_txn),
    }


def get_unreconciled_bank_transactions(
    conn: sqlite3.Connection,
    *,
    month: str | None = None,
) -> dict:
    """Get uncategorized bank transactions with summary."""
    transactions = list_bank_transactions(conn, month=month, unreconciled_only=True)
    total_debits = sum(float(t["amount"]) for t in transactions if float(t["amount"]) < 0)
    total_credits = sum(float(t["amount"]) for t in transactions if float(t["amount"]) > 0)

    return {
        "transactions": transactions,
        "count": len(transactions),
        "total_debits": round(total_debits, 2),
        "total_credits": round(total_credits, 2),
    }
