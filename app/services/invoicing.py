"""Invoice generation, status transitions, PDF rendering.

Service functions are the source of truth for billing logic.
Routes and MCP tools are thin adapters that call these.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..config import settings

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
PDFS_DIR = Path(settings.pdfs_dir)


def _rate_for_date(rates: list, entry_date: str) -> Decimal:
    """Find the rate effective on a given entry date.

    Rates are ordered newest-first. Returns the first rate whose
    effective_from <= entry_date. Falls back to the oldest rate.
    """
    for rate in rates:
        if rate["effective_from"] <= entry_date:
            return Decimal(str(rate["hourly_rate"]))
    # Fall back to oldest rate (entry predates all rate records)
    return Decimal(str(rates[-1]["hourly_rate"]))


# ---------------------------------------------------------------------------
# Invoice creation
# ---------------------------------------------------------------------------


def create_invoice(
    conn: sqlite3.Connection,
    client_id: int,
    period_start: date,
    period_end: date,
    *,
    notes: str | None = None,
) -> dict:
    """Create an invoice from unbilled time entries in the period.

    Returns the invoice dict with id, invoice_number, total, line_count.
    Raises ValueError if no billable entries or if period overlaps an
    existing invoice.
    """
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row

    # Fetch client + rate info
    client = conn.execute("SELECT * FROM client WHERE id = ?", (client_id,)).fetchone()
    if not client:
        raise ValueError(f"Client {client_id} not found")

    consultant = conn.execute("SELECT * FROM consultant LIMIT 1").fetchone()
    if not consultant:
        raise ValueError("No consultant found")

    # Load all rates for this client (ordered newest first)
    rates = conn.execute(
        "SELECT hourly_rate, effective_from FROM rate "
        "WHERE client_id = ? AND consultant_id = ? "
        "ORDER BY effective_from DESC",
        (client_id, consultant["id"]),
    ).fetchall()
    if not rates:
        raise ValueError(f"No rate found for client {client_id}")

    # Check for overlapping invoices
    overlap = conn.execute(
        "SELECT invoice_number FROM invoice "
        "WHERE client_id = ? AND status != 'VOIDED' "
        "AND period_start <= ? AND period_end >= ?",
        (client_id, period_end.isoformat(), period_start.isoformat()),
    ).fetchone()
    if overlap:
        raise ValueError(f"Period overlaps existing invoice {overlap['invoice_number']}")

    # Gather unbilled billable time entries in the period
    entries = conn.execute(
        "SELECT id, entry_date, hours, details FROM time_entry "
        "WHERE client_id = ? AND invoice_id IS NULL AND billable = 1 "
        "AND is_written_off = 0 "
        "AND entry_date >= ? AND entry_date <= ? "
        "ORDER BY entry_date",
        (client_id, period_start.isoformat(), period_end.isoformat()),
    ).fetchall()

    if not entries:
        raise ValueError(
            f"No unbilled entries for client {client_id} in {period_start} to {period_end}"
        )

    # Build invoice number: {prefix}-YYYY-MM-DD (period_end)
    invoice_number = f"{client['invoice_prefix']}-{period_end.isoformat()}"

    # Check for duplicate invoice number (voided invoices don't count)
    dup = conn.execute(
        "SELECT id FROM invoice WHERE invoice_number = ? AND status != 'VOIDED'",
        (invoice_number,),
    ).fetchone()
    if dup:
        raise ValueError(f"Invoice {invoice_number} already exists")

    # Compute per-entry rates and total
    total = Decimal("0")
    entry_rates = []
    for entry in entries:
        entry_rate = _rate_for_date(rates, entry["entry_date"])
        hours = Decimal(str(entry["hours"]))
        amount = hours * entry_rate
        total += amount
        entry_rates.append((entry, entry_rate, hours, amount))

    # Insert invoice
    cur = conn.execute(
        "INSERT INTO invoice "
        "(invoice_number, client_id, consultant_id, billing_mode, "
        " invoice_date, period_start, period_end, total, status, "
        " notes_to_client) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?)",
        (
            invoice_number,
            client_id,
            consultant["id"],
            "T_AND_M",
            date.today().isoformat(),
            period_start.isoformat(),
            period_end.isoformat(),
            str(total),
            notes,
        ),
    )
    invoice_id = cur.lastrowid

    # Insert invoice lines and freeze time entries
    for order, (entry, entry_rate, hours, amount) in enumerate(entry_rates):
        conn.execute(
            "INSERT INTO invoice_line "
            "(invoice_id, line_type, line_date, description, "
            " quantity, unit_rate, amount, source_time_entry_id, "
            " display_order) "
            "VALUES (?, 'TIME', ?, ?, ?, ?, ?, ?, ?)",
            (
                invoice_id,
                entry["entry_date"],
                entry["details"] or "Consulting",
                str(hours),
                str(entry_rate),
                str(amount),
                entry["id"],
                order,
            ),
        )
        # Freeze: link time entry to this invoice
        conn.execute(
            "UPDATE time_entry SET invoice_id = ?, updated_at = datetime('now') WHERE id = ?",
            (invoice_id, entry["id"]),
        )

    conn.commit()

    return {
        "id": invoice_id,
        "invoice_number": invoice_number,
        "total": str(total),
        "line_count": len(entries),
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
    }


# ---------------------------------------------------------------------------
# Status transitions
# ---------------------------------------------------------------------------


def submit_invoice(conn: sqlite3.Connection, invoice_id: int) -> None:
    """DRAFT → SUBMITTED."""
    _transition(conn, invoice_id, from_status="DRAFT", to_status="SUBMITTED")


def mark_paid(
    conn: sqlite3.Connection,
    invoice_id: int,
    payment_date: date,
    reference: str | None = None,
) -> None:
    """SUBMITTED → PAID."""
    _transition(conn, invoice_id, from_status="SUBMITTED", to_status="PAID")
    conn.execute(
        "UPDATE invoice SET payment_received_date = ?, "
        "payment_reference = ?, deposit_date = ?, "
        "updated_at = datetime('now') WHERE id = ?",
        (payment_date.isoformat(), reference, payment_date.isoformat(), invoice_id),
    )
    conn.commit()


def void_invoice(conn: sqlite3.Connection, invoice_id: int) -> None:
    """Any status → VOIDED. Unlinks time entries so they can be rebilled."""
    inv = conn.execute("SELECT id, status FROM invoice WHERE id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    if inv["status"] == "VOIDED":
        raise ValueError("Invoice is already voided")

    # Rename to free up the invoice number for re-use
    conn.execute(
        "UPDATE invoice SET status = 'VOIDED', "
        "invoice_number = invoice_number || '-VOID-' || id, "
        "updated_at = datetime('now') WHERE id = ?",
        (invoice_id,),
    )
    # Unlink time entries so they become billable again
    conn.execute(
        "UPDATE time_entry SET invoice_id = NULL, "
        "updated_at = datetime('now') WHERE invoice_id = ?",
        (invoice_id,),
    )
    conn.commit()


def _transition(
    conn: sqlite3.Connection,
    invoice_id: int,
    *,
    from_status: str,
    to_status: str,
) -> None:
    inv = conn.execute("SELECT id, status FROM invoice WHERE id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    if inv["status"] != from_status:
        raise ValueError(
            f"Cannot transition from {inv['status']} to {to_status} (expected {from_status})"
        )
    conn.execute(
        "UPDATE invoice SET status = ?, updated_at = datetime('now') WHERE id = ?",
        (to_status, invoice_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Invoice detail (for templates)
# ---------------------------------------------------------------------------


def get_invoice_detail(conn: sqlite3.Connection, invoice_id: int) -> dict:
    """Load everything needed to render an invoice template."""
    conn.row_factory = sqlite3.Row

    inv = conn.execute("SELECT * FROM invoice WHERE id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")

    client = conn.execute("SELECT * FROM client WHERE id = ?", (inv["client_id"],)).fetchone()
    consultant = conn.execute(
        "SELECT * FROM consultant WHERE id = ?", (inv["consultant_id"],)
    ).fetchone()
    company = conn.execute("SELECT * FROM company LIMIT 1").fetchone()
    lines = conn.execute(
        "SELECT * FROM invoice_line WHERE invoice_id = ? ORDER BY display_order",
        (invoice_id,),
    ).fetchall()

    rate_row = conn.execute(
        "SELECT hourly_rate FROM rate "
        "WHERE client_id = ? AND consultant_id = ? "
        "ORDER BY effective_from DESC LIMIT 1",
        (inv["client_id"], inv["consultant_id"]),
    ).fetchone()

    total_hours = sum(Decimal(str(row["quantity"] or 0)) for row in lines)

    return {
        "invoice": dict(inv),
        "client": dict(client),
        "consultant": dict(consultant),
        "company": dict(company) if company else {},
        "lines": [dict(row) for row in lines],
        "hourly_rate": str(rate_row["hourly_rate"]) if rate_row else "0",
        "total_hours": str(total_hours),
    }


# ---------------------------------------------------------------------------
# PDF rendering
# ---------------------------------------------------------------------------


def render_pdf(conn: sqlite3.Connection, invoice_id: int) -> str:
    """Render invoice to PDF via WeasyPrint. Returns the PDF file path."""
    from weasyprint import HTML

    detail = get_invoice_detail(conn, invoice_id)
    inv = detail["invoice"]
    client = detail["client"]

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=True,
    )
    env.filters["money"] = lambda v: f"{float(v):,.2f}"
    template = env.get_template("invoice_pdf.html")
    html_str = template.render(**detail)

    PDFS_DIR.mkdir(parents=True, exist_ok=True)
    prefix = client.get("pdf_filename_prefix") or ""
    stem = f"{prefix} {inv['invoice_number']}" if prefix else inv["invoice_number"]
    pdf_path = PDFS_DIR / f"{stem}.pdf"

    HTML(string=html_str).write_pdf(str(pdf_path))

    # Store path on invoice row
    conn.execute(
        "UPDATE invoice SET pdf_path = ?, updated_at = datetime('now') WHERE id = ?",
        (str(pdf_path), invoice_id),
    )
    conn.commit()

    return str(pdf_path)
