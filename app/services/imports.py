"""One-time historical data import from client xlsx workbooks.

Each workbook has a Timelog sheet (time entries) and an Invoice Status
sheet (invoice summaries). Column layouts vary per client — the caller
passes a config dict describing the shape.

Not designed for reuse. Just needs to work once, correctly.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from decimal import Decimal


def import_workbook(db_path: str, xlsx_path: str, config: dict) -> dict:
    """Import a single client workbook into the database.

    Returns a summary dict with counts and any validation mismatches.
    """
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        # Seed reference data
        consultant_id = _ensure_consultant(conn)
        client_id = _ensure_client(conn, config)
        _ensure_rate(conn, client_id, consultant_id, config)
        project_id = _ensure_project(conn, client_id, config)

        # Wipe existing transactional data for this client (idempotent reload)
        _delete_client_data(conn, client_id)

        # Parse Invoice Status → invoices
        invoices = _parse_invoice_status(wb, config)
        invoice_id_map = _insert_invoices(
            conn,
            invoices,
            client_id,
            consultant_id,
            config,
        )

        # Parse Timelog → time entries
        entries = _parse_timelog(wb, config)
        entry_count = _insert_time_entries(
            conn,
            entries,
            client_id,
            consultant_id,
            project_id,
            invoice_id_map,
            config,
        )

        # Generate invoice lines from time entries
        _generate_invoice_lines(conn, invoice_id_map)

        conn.commit()

        # Validate totals
        mismatches = _validate_totals(conn, invoices, invoice_id_map)

        return {
            "client": config["client_name"],
            "invoices": len(invoice_id_map),
            "time_entries": entry_count,
            "mismatches": mismatches,
        }
    finally:
        conn.close()
        wb.close()


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------


def _ensure_consultant(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
    if row:
        return row[0]
    raise ValueError("No consultant found in DB. Set up your consultant via the admin page first.")


def _ensure_client(conn: sqlite3.Connection, config: dict) -> int:
    row = conn.execute(
        "SELECT id FROM client WHERE invoice_prefix = ?",
        (config["invoice_prefix"],),
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO client (name, invoice_prefix, default_terms, payment_method) "
        "VALUES (?, ?, ?, ?)",
        (
            config["client_name"],
            config["invoice_prefix"],
            config.get("default_terms", "Net 30"),
            config.get("payment_method"),
        ),
    )
    conn.commit()
    return cur.lastrowid


def _ensure_rate(
    conn: sqlite3.Connection,
    client_id: int,
    consultant_id: int,
    config: dict,
) -> None:
    row = conn.execute(
        "SELECT id FROM rate WHERE client_id = ? AND consultant_id = ?",
        (client_id, consultant_id),
    ).fetchone()
    if row:
        return
    conn.execute(
        "INSERT INTO rate (client_id, consultant_id, effective_from, hourly_rate) "
        "VALUES (?, ?, ?, ?)",
        (client_id, consultant_id, "2025-01-01", config["hourly_rate"]),
    )
    conn.commit()


def _ensure_project(conn: sqlite3.Connection, client_id: int, config: dict) -> int:
    proj_name = config.get("project_name", "General")
    row = conn.execute(
        "SELECT id FROM project WHERE client_id = ? AND name = ?",
        (client_id, proj_name),
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO project (client_id, name, billing_type) VALUES (?, ?, ?)",
        (client_id, proj_name, config["billing_type"]),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Cleanup for idempotent reload
# ---------------------------------------------------------------------------


def _delete_client_data(conn: sqlite3.Connection, client_id: int) -> None:
    conn.execute(
        "DELETE FROM invoice_line WHERE invoice_id IN (SELECT id FROM invoice WHERE client_id = ?)",
        (client_id,),
    )
    conn.execute("DELETE FROM time_entry WHERE client_id = ?", (client_id,))
    conn.execute("DELETE FROM expense WHERE client_id = ?", (client_id,))
    conn.execute("DELETE FROM invoice WHERE client_id = ?", (client_id,))


# ---------------------------------------------------------------------------
# Parse Invoice Status sheet
# ---------------------------------------------------------------------------


def _parse_invoice_status(wb, config: dict) -> list[dict]:
    ws = wb["Invoice Status"]
    has_checksum = config.get("has_checksum", False)
    offset = 1 if has_checksum else 0
    invoices = []

    for row in ws.iter_rows(min_row=3, values_only=True):
        inv_number = row[0]
        if not inv_number or not isinstance(inv_number, str):
            continue
        inv_number = inv_number.strip()
        if inv_number.lower() in ("total", "totals"):
            continue

        invoices.append(
            {
                "invoice_number": inv_number,
                "date_invoiced": _to_date(row[1]),
                "hours": _to_decimal(row[2]),
                "amount": _to_decimal(row[3]),
                "status": _normalize_status(row[4 + offset]),
                "check_amt": _to_decimal(row[8 + offset] if len(row) > 8 + offset else None),
                "deposited": _to_date(row[9 + offset] if len(row) > 9 + offset else None),
            }
        )

    return invoices


def _normalize_status(raw) -> str:
    if not raw:
        return "DRAFT"
    s = str(raw).strip().lower()
    if s.startswith("paid"):
        return "PAID"
    if s == "submitted":
        return "SUBMITTED"
    if s == "overdue":
        return "OVERDUE"
    return "DRAFT"


# ---------------------------------------------------------------------------
# Insert invoices
# ---------------------------------------------------------------------------


def _insert_invoices(
    conn: sqlite3.Connection,
    invoices: list[dict],
    client_id: int,
    consultant_id: int,
    config: dict,
) -> dict[str, int]:
    id_map: dict[str, int] = {}
    sorted_inv = sorted(invoices, key=lambda i: i["date_invoiced"] or date.min)

    for i, inv in enumerate(sorted_inv):
        period_end = _period_end_from_number(inv["invoice_number"])
        if i == 0:
            period_start = None
        else:
            prev_end = _period_end_from_number(sorted_inv[i - 1]["invoice_number"])
            period_start = date.fromordinal(prev_end.toordinal() + 1) if prev_end else None

        cur = conn.execute(
            "INSERT INTO invoice "
            "(invoice_number, client_id, consultant_id, billing_mode, "
            " invoice_date, period_start, period_end, total, status, "
            " payment_received_date, deposit_date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                inv["invoice_number"],
                client_id,
                consultant_id,
                config["billing_type"],
                _fmt_date(inv["date_invoiced"]),
                _fmt_date(period_start),
                _fmt_date(period_end),
                str(inv["amount"]) if inv["amount"] else "0",
                inv["status"],
                _fmt_date(inv["deposited"]),
                _fmt_date(inv["deposited"]),
            ),
        )
        id_map[inv["invoice_number"]] = cur.lastrowid

    return id_map


def _period_end_from_number(inv_number: str) -> date | None:
    parts = inv_number.split("-", 1)
    if len(parts) < 2:
        return None
    try:
        return date.fromisoformat(parts[1])
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Parse Timelog sheet
# ---------------------------------------------------------------------------


def _parse_timelog(wb, config: dict) -> list[dict]:
    ws = wb["Timelog"]
    cols = config["timelog_columns"]
    header_row = config["timelog_header_row"]
    entries = []

    for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
        if not row or len(row) <= cols["date"]:
            continue
        entry_date = row[cols["date"]]
        if not entry_date:
            continue
        if isinstance(entry_date, str):
            # Stop at metadata rows (totals, terms, etc.)
            break

        if len(row) <= cols["hours"]:
            continue
        hours = _to_decimal(row[cols["hours"]])
        if hours is None or hours == 0:
            continue

        details_idx = cols.get("details")
        details = row[details_idx] if details_idx is not None and len(row) > details_idx else None
        invoice_num = None
        invoice_idx = cols.get("invoice")
        if invoice_idx is not None and len(row) > invoice_idx:
            raw = row[invoice_idx]
            if raw and isinstance(raw, str) and raw.strip().lower() != "none":
                invoice_num = raw.strip()

        billable = True
        if config.get("has_billable_flag"):
            billable_idx = cols.get("billable")
            if billable_idx is not None and len(row) > billable_idx:
                b = row[billable_idx]
                billable = bool(b and float(b) == 1.0)

        entries.append(
            {
                "entry_date": _to_date(entry_date),
                "hours": hours,
                "details": str(details).strip() if details else None,
                "invoice_number": invoice_num,
                "billable": billable,
            }
        )

    return entries


# ---------------------------------------------------------------------------
# Insert time entries
# ---------------------------------------------------------------------------


def _insert_time_entries(
    conn: sqlite3.Connection,
    entries: list[dict],
    client_id: int,
    consultant_id: int,
    project_id: int,
    invoice_id_map: dict[str, int],
    config: dict,
) -> int:
    # For clients without invoice column in timelog, map by date range
    date_to_invoice: dict[date, int] = {}
    if not config.get("timelog_has_invoice_col", True):
        date_to_invoice = _build_date_invoice_map(conn, invoice_id_map)

    count = 0
    for entry in entries:
        invoice_id = None
        if entry["invoice_number"] and entry["invoice_number"] in invoice_id_map:
            invoice_id = invoice_id_map[entry["invoice_number"]]
        elif date_to_invoice and entry["entry_date"]:
            invoice_id = date_to_invoice.get(entry["entry_date"])

        conn.execute(
            "INSERT INTO time_entry "
            "(entry_date, consultant_id, client_id, project_id, "
            " hours, details, billable, invoice_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                _fmt_date(entry["entry_date"]),
                consultant_id,
                client_id,
                project_id,
                str(entry["hours"]),
                entry["details"],
                1 if entry["billable"] else 0,
                invoice_id,
            ),
        )
        count += 1

    return count


def _build_date_invoice_map(
    conn: sqlite3.Connection,
    invoice_id_map: dict[str, int],
) -> dict[date, int]:
    if not invoice_id_map:
        return {}
    placeholders = ",".join("?" * len(invoice_id_map))
    rows = conn.execute(
        f"SELECT id, period_start, period_end FROM invoice WHERE id IN ({placeholders})",
        list(invoice_id_map.values()),
    ).fetchall()
    rows = sorted(rows, key=lambda r: r[2] or "")

    mapping: dict[date, int] = {}
    for inv_id, p_start, p_end in rows:
        if not p_end:
            continue
        end = date.fromisoformat(p_end)
        start = date.fromisoformat(p_start) if p_start else date.min
        d = start
        while d <= end:
            mapping[d] = inv_id
            d = date.fromordinal(d.toordinal() + 1)

    return mapping


# ---------------------------------------------------------------------------
# Generate invoice lines
# ---------------------------------------------------------------------------


def _generate_invoice_lines(
    conn: sqlite3.Connection,
    invoice_id_map: dict[str, int],
) -> None:
    for inv_id in invoice_id_map.values():
        rows = conn.execute(
            "SELECT id, entry_date, hours, details FROM time_entry "
            "WHERE invoice_id = ? ORDER BY entry_date",
            (inv_id,),
        ).fetchall()

        rate_row = conn.execute(
            "SELECT r.hourly_rate FROM rate r "
            "JOIN invoice i ON r.client_id = i.client_id "
            "  AND r.consultant_id = i.consultant_id "
            "WHERE i.id = ? ORDER BY r.effective_from DESC LIMIT 1",
            (inv_id,),
        ).fetchone()
        hourly_rate = Decimal(str(rate_row[0])) if rate_row else Decimal("0")

        for order, (te_id, te_date, hours, details) in enumerate(rows):
            hours_dec = Decimal(str(hours))
            amount = hours_dec * hourly_rate
            conn.execute(
                "INSERT INTO invoice_line "
                "(invoice_id, line_type, line_date, description, "
                " quantity, unit_rate, amount, source_time_entry_id, display_order) "
                "VALUES (?, 'TIME', ?, ?, ?, ?, ?, ?, ?)",
                (
                    inv_id,
                    te_date,
                    details or "Consulting",
                    str(hours_dec),
                    str(hourly_rate),
                    str(amount),
                    te_id,
                    order,
                ),
            )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _validate_totals(
    conn: sqlite3.Connection,
    invoices: list[dict],
    invoice_id_map: dict[str, int],
) -> list[dict]:
    mismatches = []
    for inv in invoices:
        inv_num = inv["invoice_number"]
        inv_id = invoice_id_map.get(inv_num)
        if not inv_id:
            continue

        row = conn.execute(
            "SELECT COALESCE(SUM(hours), 0) FROM time_entry WHERE invoice_id = ? AND billable = 1",
            (inv_id,),
        ).fetchone()
        db_hours = Decimal(str(row[0]))
        expected_hours = inv["hours"] or Decimal("0")

        if abs(db_hours - expected_hours) > Decimal("0.01"):
            mismatches.append(
                {
                    "invoice": inv_num,
                    "field": "hours",
                    "expected": str(expected_hours),
                    "actual": str(db_hours),
                }
            )

    return mismatches


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_date(val) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val.strip())
        except ValueError:
            return None
    return None


def _to_decimal(val) -> Decimal | None:
    if val is None:
        return None
    try:
        return Decimal(str(val))
    except Exception:
        return None


def _fmt_date(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)
