"""HTMX-driven web routes — thin adapters over services."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.responses import StreamingResponse

from ..config import settings
from ..services.admin import (
    create_company,
    create_consultant,
    get_company,
    get_default_consultant,
    update_company,
    update_consultant,
)
from ..services.analytics import get_pnl_summary, get_revenue_by_client
from ..services.banking import list_bank_transactions
from ..services.expenses import (
    EXPENSE_CATEGORIES,
    create_expense,
    delete_expense,
    list_expenses,
    mark_reimbursed,
    update_expense,
)
from ..services.invoicing import (
    create_invoice,
    get_invoice_detail,
    mark_paid,
    render_pdf,
    submit_invoice,
    void_invoice,
)
from ..services.payroll import list_payroll_runs
from ..services.reconciliation import get_monthly_reconciliation
from ..services.scorp import (
    list_distributions,
    list_estimated_tax_payments,
    list_health_insurance_payments,
)
from ..services.time import get_unbilled_summary

router = APIRouter()


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _templates():
    from ..main import templates

    return templates


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------


@router.get("/clients", response_class=HTMLResponse)
def client_list(request: Request, show_inactive: bool = False):
    conn = _get_db()
    try:
        where = "" if show_inactive else "WHERE c.active = 1 "
        clients = conn.execute(
            "SELECT c.*, "
            "  (SELECT hourly_rate FROM rate "
            "   WHERE client_id = c.id ORDER BY effective_from DESC LIMIT 1"
            "  ) AS hourly_rate "
            f"FROM client c {where}"
            "ORDER BY c.active DESC, c.name"
        ).fetchall()
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="clients.html",
        request=request,
        context={
            "title": "Clients",
            "clients": [dict(r) for r in clients],
            "show_inactive": show_inactive,
        },
    )


@router.get("/clients/new", response_class=HTMLResponse)
def client_new(request: Request):
    return _templates().TemplateResponse(
        name="client_detail.html",
        request=request,
        context={"title": "New Client", "client": {}, "hourly_rate": ""},
    )


@router.post("/clients", response_class=HTMLResponse)
def client_create(
    request: Request,
    name: str = Form(...),
    invoice_prefix: str = Form(...),
    bill_to_address: str = Form(default=""),
    bill_to_emails: str = Form(default=""),
    default_terms: str = Form(default="Net 30"),
    payment_method: str = Form(default=""),
    payment_instructions: str = Form(default=""),
    cadence: str = Form(default=""),
    pdf_filename_prefix: str = Form(default=""),
    hourly_rate: str = Form(default=""),
):
    conn = _get_db()
    try:
        cur = conn.execute(
            "INSERT INTO client "
            "(name, invoice_prefix, bill_to_address, bill_to_emails, "
            " default_terms, payment_method, payment_instructions, cadence, "
            " pdf_filename_prefix) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                invoice_prefix,
                bill_to_address or None,
                bill_to_emails or None,
                default_terms,
                payment_method or None,
                payment_instructions or None,
                cadence or None,
                pdf_filename_prefix or None,
            ),
        )
        client_id = cur.lastrowid

        if hourly_rate:
            consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
            if consultant:
                conn.execute(
                    "INSERT INTO rate (client_id, consultant_id, "
                    "effective_from, hourly_rate) VALUES (?, ?, ?, ?)",
                    (client_id, consultant["id"], date.today().isoformat(), hourly_rate),
                )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url=f"/clients/{client_id}", status_code=303)


@router.get("/clients/{client_id}", response_class=HTMLResponse)
def client_detail(request: Request, client_id: int):
    conn = _get_db()
    try:
        client = conn.execute("SELECT * FROM client WHERE id = ?", (client_id,)).fetchone()
        if not client:
            return RedirectResponse(url="/clients", status_code=303)
        rate_row = conn.execute(
            "SELECT hourly_rate FROM rate WHERE client_id = ? ORDER BY effective_from DESC LIMIT 1",
            (client_id,),
        ).fetchone()
        rate_history = conn.execute(
            "SELECT hourly_rate, effective_from FROM rate "
            "WHERE client_id = ? ORDER BY effective_from DESC",
            (client_id,),
        ).fetchall()

        # Summary metrics
        metrics = conn.execute(
            "SELECT "
            "  COUNT(*) AS invoice_count, "
            "  COALESCE(SUM(total), 0) AS total_billed, "
            "  COALESCE(SUM(CASE WHEN status = 'PAID' THEN total ELSE 0 END), 0) AS total_paid, "
            "  COALESCE(SUM(CASE WHEN status IN ('SUBMITTED', 'OVERDUE') "
            "    THEN total ELSE 0 END), 0) AS outstanding "
            "FROM invoice WHERE client_id = ? AND status != 'VOIDED'",
            (client_id,),
        ).fetchone()

        hours_row = conn.execute(
            "SELECT COALESCE(SUM(hours), 0) AS total_hours "
            "FROM time_entry WHERE client_id = ? AND billable = 1",
            (client_id,),
        ).fetchone()

        # Invoices for this client
        invoices = conn.execute(
            "SELECT i.*, "
            "  (SELECT COALESCE(SUM(te.hours), 0) "
            "   FROM time_entry te WHERE te.invoice_id = i.id) AS hours "
            "FROM invoice i WHERE i.client_id = ? AND i.status != 'VOIDED' "
            "ORDER BY i.invoice_date DESC",
            (client_id,),
        ).fetchall()

        # Uninvoiced billable time
        unbilled = conn.execute(
            "SELECT entry_date, hours, details "
            "FROM time_entry "
            "WHERE client_id = ? AND invoice_id IS NULL AND billable = 1 "
            "AND is_written_off = 0 "
            "ORDER BY entry_date DESC",
            (client_id,),
        ).fetchall()
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="client_detail.html",
        request=request,
        context={
            "title": client["name"],
            "client": dict(client),
            "hourly_rate": str(rate_row["hourly_rate"]) if rate_row else "",
            "rate_history": [dict(r) for r in rate_history],
            "metrics": dict(metrics),
            "total_hours": float(hours_row["total_hours"]),
            "invoices": [dict(r) for r in invoices],
            "unbilled": [dict(r) for r in unbilled],
        },
    )


@router.post("/clients/{client_id}")
def client_update(
    client_id: int,
    name: str = Form(...),
    invoice_prefix: str = Form(...),
    bill_to_address: str = Form(default=""),
    bill_to_emails: str = Form(default=""),
    default_terms: str = Form(default="Net 30"),
    payment_method: str = Form(default=""),
    payment_instructions: str = Form(default=""),
    cadence: str = Form(default=""),
    pdf_filename_prefix: str = Form(default=""),
    hourly_rate: str = Form(default=""),
    active: str = Form(default="off"),
):
    conn = _get_db()
    try:
        conn.execute(
            "UPDATE client SET name=?, invoice_prefix=?, bill_to_address=?, "
            "bill_to_emails=?, default_terms=?, payment_method=?, "
            "payment_instructions=?, cadence=?, pdf_filename_prefix=?, "
            "active=?, updated_at=datetime('now') WHERE id=?",
            (
                name,
                invoice_prefix,
                bill_to_address or None,
                bill_to_emails or None,
                default_terms,
                payment_method or None,
                payment_instructions or None,
                cadence or None,
                pdf_filename_prefix or None,
                1 if active == "on" else 0,
                client_id,
            ),
        )

        # Update rate if changed (creates new row to preserve history)
        if hourly_rate:
            current = conn.execute(
                "SELECT hourly_rate FROM rate WHERE client_id = ? "
                "ORDER BY effective_from DESC LIMIT 1",
                (client_id,),
            ).fetchone()
            new_rate = Decimal(hourly_rate)
            if not current or Decimal(str(current["hourly_rate"])) != new_rate:
                consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
                if consultant:
                    conn.execute(
                        "INSERT INTO rate (client_id, consultant_id, "
                        "effective_from, hourly_rate) VALUES (?, ?, ?, ?)",
                        (client_id, consultant["id"], date.today().isoformat(), str(new_rate)),
                    )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url=f"/clients/{client_id}", status_code=303)


# ---------------------------------------------------------------------------
# Time entries
# ---------------------------------------------------------------------------


@router.get("/time", response_class=HTMLResponse)
def time_list(
    request: Request,
    start: str = Query(default=""),
    end: str = Query(default=""),
    client_id: str = Query(default=""),
    invoiced: str = Query(default="no"),
):
    conn = _get_db()
    try:
        conditions = []
        params: list = []

        if start:
            conditions.append("te.entry_date >= ?")
            params.append(start)
        if end:
            conditions.append("te.entry_date <= ?")
            params.append(end)
        if client_id:
            conditions.append("te.client_id = ?")
            params.append(int(client_id))
        if invoiced == "no":
            conditions.append("te.invoice_id IS NULL")
            conditions.append("te.is_written_off = 0")
        elif invoiced == "yes":
            conditions.append("te.invoice_id IS NOT NULL")
        elif invoiced == "written_off":
            conditions.append("te.is_written_off = 1")
        # invoiced == "all" → no filter

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        entries = conn.execute(
            "SELECT te.*, c.name AS client_name, "
            "  te.invoice_id IS NOT NULL AS is_invoiced, "
            "  i.invoice_number "
            "FROM time_entry te "
            "JOIN client c ON te.client_id = c.id "
            "LEFT JOIN invoice i ON te.invoice_id = i.id "
            f"{where} "
            "ORDER BY te.entry_date DESC, te.id DESC",
            params,
        ).fetchall()

        clients = conn.execute(
            "SELECT id, name FROM client WHERE active = 1 ORDER BY name"
        ).fetchall()

        unbilled_summary = None
        if invoiced == "no":
            unbilled_summary = get_unbilled_summary(
                conn,
                client_id=int(client_id) if client_id else None,
                start=date.fromisoformat(start) if start else None,
                end=date.fromisoformat(end) if end else None,
            )
    finally:
        conn.close()

    export_params = {}
    if start:
        export_params["start"] = start
    if end:
        export_params["end"] = end
    if client_id:
        export_params["client_id"] = client_id
    if invoiced != "no":
        export_params["invoiced"] = invoiced

    return _templates().TemplateResponse(
        name="time.html",
        request=request,
        context={
            "title": "Time",
            "entries": [dict(e) for e in entries],
            "clients": [dict(c) for c in clients],
            "today": date.today().isoformat(),
            "filter_start": start,
            "filter_end": end,
            "filter_client_id": client_id,
            "filter_invoiced": invoiced,
            "export_qs": urlencode(export_params),
            "unbilled_summary": unbilled_summary,
        },
    )


@router.get("/time/export.csv")
def time_export_csv(
    start: str = Query(default=""),
    end: str = Query(default=""),
    client_id: str = Query(default=""),
    invoiced: str = Query(default="no"),
):
    conn = _get_db()
    try:
        conditions = []
        params: list = []

        if start:
            conditions.append("te.entry_date >= ?")
            params.append(start)
        if end:
            conditions.append("te.entry_date <= ?")
            params.append(end)
        if client_id:
            conditions.append("te.client_id = ?")
            params.append(int(client_id))
        if invoiced == "no":
            conditions.append("te.invoice_id IS NULL")
            conditions.append("te.is_written_off = 0")
        elif invoiced == "yes":
            conditions.append("te.invoice_id IS NOT NULL")
        elif invoiced == "written_off":
            conditions.append("te.is_written_off = 1")

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        entries = conn.execute(
            "SELECT te.*, c.name AS client_name, "
            "  i.invoice_number "
            "FROM time_entry te "
            "JOIN client c ON te.client_id = c.id "
            "LEFT JOIN invoice i ON te.invoice_id = i.id "
            f"{where} "
            "ORDER BY te.entry_date DESC, te.id DESC",
            params,
        ).fetchall()
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Client", "Hours", "Details", "Billable", "Invoice"])
    for e in entries:
        writer.writerow(
            [
                e["entry_date"],
                e["client_name"],
                f"{float(e['hours']):.2f}",
                e["details"] or "",
                "Yes" if e["billable"] else "No",
                e["invoice_number"] or "",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=time.csv"},
    )


@router.post("/time")
def time_create(
    entry_date: str = Form(...),
    client_id: int = Form(...),
    hours: str = Form(...),
    details: str = Form(default=""),
    billable: str = Form(default="off"),
):
    conn = _get_db()
    try:
        consultant = conn.execute("SELECT id FROM consultant LIMIT 1").fetchone()
        conn.execute(
            "INSERT INTO time_entry "
            "(entry_date, consultant_id, client_id, hours, details, billable) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                entry_date,
                consultant["id"],
                client_id,
                hours,
                details or None,
                1 if billable == "on" else 0,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url="/time", status_code=303)


@router.post("/time/{entry_id}")
def time_update(
    entry_id: int,
    entry_date: str = Form(...),
    client_id: int = Form(...),
    hours: str = Form(...),
    details: str = Form(default=""),
    billable: str = Form(default="off"),
):
    conn = _get_db()
    try:
        # Only allow editing uninvoiced entries
        existing = conn.execute(
            "SELECT invoice_id FROM time_entry WHERE id = ?", (entry_id,)
        ).fetchone()
        if existing and existing["invoice_id"]:
            return RedirectResponse(url="/time", status_code=303)

        conn.execute(
            "UPDATE time_entry SET entry_date=?, client_id=?, hours=?, "
            "details=?, billable=?, updated_at=datetime('now') WHERE id=?",
            (
                entry_date,
                client_id,
                hours,
                details or None,
                1 if billable == "on" else 0,
                entry_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url="/time", status_code=303)


@router.post("/time/{entry_id}/delete")
def time_delete(entry_id: int):
    conn = _get_db()
    try:
        existing = conn.execute(
            "SELECT invoice_id FROM time_entry WHERE id = ?",
            (entry_id,),
        ).fetchone()
        if not existing or existing["invoice_id"]:
            return RedirectResponse(url="/time", status_code=303)

        conn.execute("DELETE FROM time_entry WHERE id = ?", (entry_id,))
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url="/time", status_code=303)


@router.post("/time/{entry_id}/write-off")
def time_write_off(request: Request, entry_id: int):
    conn = _get_db()
    try:
        existing = conn.execute(
            "SELECT invoice_id FROM time_entry WHERE id = ?",
            (entry_id,),
        ).fetchone()
        if not existing or existing["invoice_id"]:
            return RedirectResponse(url="/time", status_code=303)

        conn.execute(
            "UPDATE time_entry SET is_written_off = 1, updated_at = datetime('now') WHERE id = ?",
            (entry_id,),
        )
        conn.commit()
    finally:
        conn.close()

    referer = request.headers.get("referer", "/time")
    return RedirectResponse(url=referer, status_code=303)


@router.post("/time/{entry_id}/undo-write-off")
def time_undo_write_off(request: Request, entry_id: int):
    conn = _get_db()
    try:
        conn.execute(
            "UPDATE time_entry SET is_written_off = 0, "
            "updated_at = datetime('now') "
            "WHERE id = ? AND is_written_off = 1",
            (entry_id,),
        )
        conn.commit()
    finally:
        conn.close()

    referer = request.headers.get("referer", "/time")
    return RedirectResponse(url=referer, status_code=303)


@router.post("/clients/{client_id}/write-off-unbilled")
def client_write_off_unbilled(client_id: int):
    conn = _get_db()
    try:
        conn.execute(
            "UPDATE time_entry SET is_written_off = 1, "
            "updated_at = datetime('now') "
            "WHERE client_id = ? AND invoice_id IS NULL "
            "AND billable = 1 AND is_written_off = 0",
            (client_id,),
        )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url=f"/clients/{client_id}", status_code=303)


# ---------------------------------------------------------------------------
# Expenses
# ---------------------------------------------------------------------------


@router.get("/expenses", response_class=HTMLResponse)
def expense_list(
    request: Request,
    start: str = Query(default=""),
    end: str = Query(default=""),
    client_id: str = Query(default=""),
    category: str = Query(default=""),
    payment_source: str = Query(default="all"),
    billable: str = Query(default="all"),
):
    conn = _get_db()
    try:
        expenses_list = list_expenses(
            conn,
            client_id=int(client_id) if client_id else None,
            start=date.fromisoformat(start) if start else None,
            end=date.fromisoformat(end) if end else None,
            billable=billable,
            payment_source=payment_source,
            category=category or None,
        )
        clients = conn.execute(
            "SELECT id, name FROM client WHERE active = 1 ORDER BY name"
        ).fetchall()

        # Summary stats from the filtered results
        summary = {
            "count": len(expenses_list),
            "total": sum(float(e["amount"]) for e in expenses_list),
            "business": sum(
                float(e["amount"]) for e in expenses_list if e["payment_source"] == "BUSINESS"
            ),
            "personal": sum(
                float(e["amount"]) for e in expenses_list if e["payment_source"] == "PERSONAL"
            ),
            "unreimbursed": sum(
                float(e["amount"])
                for e in expenses_list
                if e["payment_source"] == "PERSONAL" and not e["reimbursed_date"]
            ),
        }
    finally:
        conn.close()

    # Build query string for CSV export (preserves current filters)
    export_params = {}
    if start:
        export_params["start"] = start
    if end:
        export_params["end"] = end
    if client_id:
        export_params["client_id"] = client_id
    if category:
        export_params["category"] = category
    if payment_source != "all":
        export_params["payment_source"] = payment_source
    if billable != "all":
        export_params["billable"] = billable

    return _templates().TemplateResponse(
        name="expenses.html",
        request=request,
        context={
            "title": "Expenses",
            "expenses": expenses_list,
            "summary": summary,
            "clients": [dict(c) for c in clients],
            "categories": EXPENSE_CATEGORIES,
            "today": date.today().isoformat(),
            "filter_start": start,
            "filter_end": end,
            "filter_client_id": client_id,
            "filter_category": category,
            "filter_payment_source": payment_source,
            "filter_billable": billable,
            "export_qs": urlencode(export_params),
        },
    )


@router.get("/expenses/export.csv")
def expense_export_csv(
    start: str = Query(default=""),
    end: str = Query(default=""),
    client_id: str = Query(default=""),
    category: str = Query(default=""),
    payment_source: str = Query(default="all"),
    billable: str = Query(default="all"),
):
    conn = _get_db()
    try:
        expenses_list = list_expenses(
            conn,
            client_id=int(client_id) if client_id else None,
            start=date.fromisoformat(start) if start else None,
            end=date.fromisoformat(end) if end else None,
            billable=billable,
            payment_source=payment_source,
            category=category or None,
        )
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Date",
            "Vendor",
            "Category",
            "Amount",
            "Payment Source",
            "Client",
            "Billable",
            "Reimbursed Date",
            "Notes",
        ]
    )
    for e in expenses_list:
        writer.writerow(
            [
                e["incurred_date"],
                e["vendor"] or "",
                e["category"] or "",
                f"{float(e['amount']):.2f}",
                e["payment_source"],
                e["client_name"] or "",
                "Yes" if e["billable"] else "No",
                e["reimbursed_date"] or "",
                e["notes"] or "",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=expenses.csv"},
    )


@router.post("/expenses")
def expense_create(
    incurred_date: str = Form(...),
    amount: str = Form(...),
    vendor: str = Form(default=""),
    category: str = Form(default=""),
    payment_source: str = Form(default="BUSINESS"),
    client_id: str = Form(default=""),
    billable: str = Form(default="off"),
    notes: str = Form(default=""),
):
    conn = _get_db()
    try:
        create_expense(
            conn,
            incurred_date=date.fromisoformat(incurred_date),
            amount=amount,
            vendor=vendor or None,
            category=category or None,
            payment_source=payment_source,
            client_id=int(client_id) if client_id else None,
            billable=billable == "on",
            notes=notes or None,
        )
    finally:
        conn.close()

    return RedirectResponse(url="/expenses", status_code=303)


@router.post("/expenses/{expense_id}")
def expense_update(
    expense_id: int,
    incurred_date: str = Form(...),
    amount: str = Form(...),
    vendor: str = Form(default=""),
    category: str = Form(default=""),
    payment_source: str = Form(default="BUSINESS"),
    client_id: str = Form(default=""),
    billable: str = Form(default="off"),
    notes: str = Form(default=""),
):
    conn = _get_db()
    try:
        update_expense(
            conn,
            expense_id,
            incurred_date=date.fromisoformat(incurred_date),
            amount=amount,
            vendor=vendor or None,
            category=category or None,
            payment_source=payment_source,
            client_id=int(client_id) if client_id else None,
            billable=billable == "on",
            notes=notes or None,
        )
    finally:
        conn.close()

    return RedirectResponse(url="/expenses", status_code=303)


@router.post("/expenses/{expense_id}/delete")
def expense_delete(expense_id: int):
    conn = _get_db()
    try:
        delete_expense(conn, expense_id)
    finally:
        conn.close()

    return RedirectResponse(url="/expenses", status_code=303)


@router.post("/expenses/{expense_id}/reimburse")
def expense_reimburse(expense_id: int):
    conn = _get_db()
    try:
        mark_reimbursed(conn, expense_id)
    finally:
        conn.close()

    return RedirectResponse(url="/expenses", status_code=303)


# ---------------------------------------------------------------------------
# Invoice list
# ---------------------------------------------------------------------------


@router.get("/invoices", response_class=HTMLResponse)
def invoice_list(
    request: Request,
    show_voided: str = Query(default=""),
    client_id: str = Query(default=""),
    start: str = Query(default=""),
    end: str = Query(default=""),
):
    conn = _get_db()
    try:
        conditions: list[str] = []
        params: list = []

        if not show_voided:
            conditions.append("i.status != 'VOIDED'")
        if client_id:
            conditions.append("i.client_id = ?")
            params.append(int(client_id))
        if start:
            conditions.append("i.invoice_date >= ?")
            params.append(start)
        if end:
            conditions.append("i.invoice_date <= ?")
            params.append(end)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        invoices = conn.execute(
            "SELECT i.*, c.name AS client_name, "
            "  (SELECT COALESCE(SUM(te.hours), 0) "
            "   FROM time_entry te WHERE te.invoice_id = i.id) AS hours "
            f"FROM invoice i JOIN client c ON i.client_id = c.id "
            f"{where} "
            "ORDER BY i.invoice_date DESC",
            params,
        ).fetchall()
        clients = conn.execute(
            "SELECT id, name, invoice_prefix FROM client WHERE active = 1 ORDER BY name"
        ).fetchall()
    finally:
        conn.close()

    # Build query string for CSV export link (preserves current filters)
    export_params = {}
    if show_voided:
        export_params["show_voided"] = "1"
    if client_id:
        export_params["client_id"] = client_id
    if start:
        export_params["start"] = start
    if end:
        export_params["end"] = end

    return _templates().TemplateResponse(
        name="invoices.html",
        request=request,
        context={
            "title": "Invoices",
            "invoices": [dict(r) for r in invoices],
            "clients": [dict(r) for r in clients],
            "show_voided": bool(show_voided),
            "filter_client_id": client_id,
            "filter_start": start,
            "filter_end": end,
            "export_qs": urlencode(export_params),
        },
    )


@router.get("/invoices/export.csv")
def invoice_export_csv(
    show_voided: str = Query(default=""),
    client_id: str = Query(default=""),
    start: str = Query(default=""),
    end: str = Query(default=""),
):
    conn = _get_db()
    try:
        conditions: list[str] = []
        params: list = []

        if not show_voided:
            conditions.append("i.status != 'VOIDED'")
        if client_id:
            conditions.append("i.client_id = ?")
            params.append(int(client_id))
        if start:
            conditions.append("i.invoice_date >= ?")
            params.append(start)
        if end:
            conditions.append("i.invoice_date <= ?")
            params.append(end)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        invoices = conn.execute(
            "SELECT i.invoice_number, c.name AS client_name, "
            "  i.invoice_date, i.status, i.total, "
            "  (SELECT COALESCE(SUM(te.hours), 0) "
            "   FROM time_entry te WHERE te.invoice_id = i.id) AS hours "
            f"FROM invoice i JOIN client c ON i.client_id = c.id "
            f"{where} "
            "ORDER BY i.invoice_date DESC",
            params,
        ).fetchall()
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Invoice", "Client", "Date", "Status", "Hours", "Amount"])
    for inv in invoices:
        writer.writerow(
            [
                inv["invoice_number"],
                inv["client_name"],
                inv["invoice_date"],
                inv["status"],
                f"{inv['hours']:.2f}",
                f"{inv['total']:.2f}",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=invoices.csv"},
    )


# ---------------------------------------------------------------------------
# Create invoice
# ---------------------------------------------------------------------------


@router.get("/invoices/new", response_class=HTMLResponse)
def invoice_preview(
    request: Request,
    client_id: int = Query(...),
    period_start: str = Query(...),
    period_end: str = Query(...),
):
    conn = _get_db()
    try:
        client = conn.execute("SELECT * FROM client WHERE id = ?", (client_id,)).fetchone()
        entries = conn.execute(
            "SELECT * FROM time_entry "
            "WHERE client_id = ? AND invoice_id IS NULL AND billable = 1 "
            "AND is_written_off = 0 "
            "AND entry_date >= ? AND entry_date <= ? "
            "ORDER BY entry_date",
            (client_id, period_start, period_end),
        ).fetchall()
        rate_row = conn.execute(
            "SELECT hourly_rate FROM rate WHERE client_id = ? ORDER BY effective_from DESC LIMIT 1",
            (client_id,),
        ).fetchone()
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="invoice_preview.html",
        request=request,
        context={
            "title": "Preview Invoice",
            "client": dict(client) if client else {},
            "entries": [dict(e) for e in entries],
            "hourly_rate": float(rate_row["hourly_rate"]) if rate_row else 0,
            "period_start": period_start,
            "period_end": period_end,
        },
    )


@router.post("/invoices")
def invoice_create(
    client_id: int = Form(...),
    period_start: str = Form(...),
    period_end: str = Form(...),
    notes: str = Form(default=""),
):
    conn = _get_db()
    try:
        result = create_invoice(
            conn,
            client_id,
            date.fromisoformat(period_start),
            date.fromisoformat(period_end),
            notes=notes or None,
        )
        try:
            render_pdf(conn, result["id"])
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "PDF rendering failed for invoice %s — invoice was created successfully",
                result["id"],
            )
    finally:
        conn.close()

    return RedirectResponse(url=f"/invoices/{result['id']}", status_code=303)


# ---------------------------------------------------------------------------
# Invoice detail + actions
# ---------------------------------------------------------------------------


@router.get("/invoices/{invoice_id}", response_class=HTMLResponse)
def invoice_detail(request: Request, invoice_id: int):
    conn = _get_db()
    try:
        detail = get_invoice_detail(conn, invoice_id)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="invoice_detail.html",
        request=request,
        context={"title": detail["invoice"]["invoice_number"], **detail},
    )


@router.get("/invoices/{invoice_id}/pdf")
def invoice_pdf_download(invoice_id: int):
    conn = _get_db()
    try:
        inv = conn.execute(
            "SELECT i.pdf_path, i.invoice_number, c.pdf_filename_prefix "
            "FROM invoice i JOIN client c ON i.client_id = c.id "
            "WHERE i.id = ?",
            (invoice_id,),
        ).fetchone()
        if not inv:
            raise ValueError("Invoice not found")

        pdf_path = inv["pdf_path"]
        if not pdf_path or not Path(pdf_path).exists():
            pdf_path = render_pdf(conn, invoice_id)
    finally:
        conn.close()

    prefix = inv["pdf_filename_prefix"] or ""
    stem = f"{prefix} {inv['invoice_number']}" if prefix else inv["invoice_number"]
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"{stem}.pdf",
    )


@router.post("/invoices/{invoice_id}/submit")
def invoice_submit(invoice_id: int):
    conn = _get_db()
    try:
        submit_invoice(conn, invoice_id)
    finally:
        conn.close()
    return RedirectResponse(url=f"/invoices/{invoice_id}", status_code=303)


@router.post("/invoices/{invoice_id}/paid")
def invoice_mark_paid(
    invoice_id: int,
    payment_date: str = Form(...),
    reference: str = Form(default=""),
):
    conn = _get_db()
    try:
        mark_paid(
            conn,
            invoice_id,
            date.fromisoformat(payment_date),
            reference=reference or None,
        )
    finally:
        conn.close()
    return RedirectResponse(url=f"/invoices/{invoice_id}", status_code=303)


@router.post("/invoices/{invoice_id}/void")
def invoice_void(invoice_id: int):
    conn = _get_db()
    try:
        void_invoice(conn, invoice_id)
    finally:
        conn.close()
    return RedirectResponse(url=f"/invoices/{invoice_id}", status_code=303)


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------


@router.get("/admin", response_class=HTMLResponse)
def admin_index(request: Request):
    conn = _get_db()
    try:
        company = get_company(conn)
        consultant = get_default_consultant(conn)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="admin_index.html",
        request=request,
        context={
            "title": "Settings",
            "company_name": company["name"] if company else None,
            "consultant_name": consultant["name"] if consultant else None,
        },
    )


@router.get("/admin/company", response_class=HTMLResponse)
def company_detail(request: Request):
    conn = _get_db()
    try:
        company = get_company(conn)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="company_detail.html",
        request=request,
        context={"title": "Company Info", "company": company or {}},
    )


@router.post("/admin/company")
def company_save(
    name: str = Form(...),
    display_name: str = Form(default=""),
    address: str = Form(default=""),
    phone: str = Form(default=""),
    email: str = Form(default=""),
):
    conn = _get_db()
    try:
        existing = get_company(conn)
        if existing:
            update_company(
                conn,
                name=name,
                display_name=display_name or None,
                address=address or None,
                phone=phone or None,
                email=email or None,
            )
        else:
            create_company(
                conn,
                name=name,
                display_name=display_name or None,
                address=address or None,
                phone=phone or None,
                email=email or None,
            )
    finally:
        conn.close()

    return RedirectResponse(url="/admin/company", status_code=303)


# ---------------------------------------------------------------------------
# Admin: Consultant
# ---------------------------------------------------------------------------


@router.get("/admin/consultant", response_class=HTMLResponse)
def consultant_detail(request: Request):
    conn = _get_db()
    try:
        consultant = get_default_consultant(conn)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="consultant_detail.html",
        request=request,
        context={"title": "Consultant", "consultant": consultant or {}},
    )


@router.post("/admin/consultant")
def consultant_save(
    name: str = Form(...),
    email: str = Form(...),
    consultant_id: int = Form(default=0),
    address: str = Form(default=""),
    phone: str = Form(default=""),
):
    conn = _get_db()
    try:
        if consultant_id:
            update_consultant(
                conn,
                consultant_id,
                name=name,
                email=email,
                address=address or None,
                phone=phone or None,
            )
        else:
            create_consultant(
                conn,
                name=name,
                email=email,
                address=address or None,
                phone=phone or None,
            )
    finally:
        conn.close()

    return RedirectResponse(url="/admin/consultant", status_code=303)


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


@router.get("/reconciliation", response_class=HTMLResponse)
def reconciliation_dashboard(
    request: Request,
    year: int = Query(default=None),
    month: int = Query(default=None),
):
    today = date.today()
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    conn = _get_db()
    try:
        report = get_monthly_reconciliation(conn, year, month)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="reconciliation.html",
        request=request,
        context={
            "title": f"Reconciliation — {year}-{month:02d}",
            "report": report,
            "year": year,
            "month": month,
        },
    )


# ---------------------------------------------------------------------------
# Finances
# ---------------------------------------------------------------------------


def _period_dates(
    period: str,
    custom_start: str | None = None,
    custom_end: str | None = None,
) -> tuple[date, date]:
    """Convert period label to (start, end) dates."""
    today = date.today()
    if period == "custom" and custom_start and custom_end:
        return date.fromisoformat(custom_start), date.fromisoformat(custom_end)
    if period == "mtd":
        return date(today.year, today.month, 1), today
    elif period == "qtd":
        q_start_month = ((today.month - 1) // 3) * 3 + 1
        return date(today.year, q_start_month, 1), today
    else:  # ytd
        return date(today.year, 1, 1), today


@router.get("/finances", response_class=HTMLResponse)
def finances_page(request: Request):
    """Finances shell — dashboard tab loads via HTMX."""
    return _templates().TemplateResponse(
        name="finances.html",
        request=request,
        context={"title": "Finances"},
    )


@router.get("/finances/dashboard", response_class=HTMLResponse)
def finances_dashboard(
    request: Request,
    period: str = "ytd",
    start: str = Query(default=None, alias="start"),
    end: str = Query(default=None, alias="end"),
):
    """HTMX partial: finances dashboard hero cards."""
    start_d, end_d = _period_dates(period, start, end)
    conn = _get_db()
    try:
        pnl = get_pnl_summary(conn, start=start_d, end=end_d)
        dist_result = list_distributions(conn)
        total_distributions = sum(
            float(d["amount"])
            for d in dist_result["distributions"]
            if start_d.isoformat() <= d["distribution_date"] <= end_d.isoformat()
        )
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="_finances_dashboard.html",
        request=request,
        context={
            "pnl": pnl,
            "total_distributions": total_distributions,
            "period": period,
        },
    )


def _filter_transactions_by_period(txns, start_d, end_d):
    """Filter transactions list to a date range."""
    s = start_d.isoformat()
    e = end_d.isoformat()
    return [t for t in txns if s <= t["posted_date"] <= e]


@router.get("/finances/transactions", response_class=HTMLResponse)
def finances_transactions(
    request: Request,
    period: str = "ytd",
    start: str = Query(default=None),
    end: str = Query(default=None),
    category: str = Query(default=None),
):
    """HTMX partial: bank transactions list."""
    start_d, end_d = _period_dates(period, start, end)
    conn = _get_db()
    try:
        txns = list_bank_transactions(conn)
    finally:
        conn.close()

    txns = _filter_transactions_by_period(txns, start_d, end_d)
    if category:
        txns = [t for t in txns if t.get("confirmed_category") == category]

    return _templates().TemplateResponse(
        name="_finances_transactions.html",
        request=request,
        context={
            "transactions": txns,
            "category": category,
            "period": period,
        },
    )


@router.get("/finances/transactions/csv")
def finances_transactions_csv(
    request: Request,
    period: str = "ytd",
    start: str = Query(default=None),
    end: str = Query(default=None),
    category: str = Query(default=None),
):
    """Export bank transactions as CSV."""
    start_d, end_d = _period_dates(period, start, end)
    conn = _get_db()
    try:
        txns = list_bank_transactions(conn)
    finally:
        conn.close()

    txns = _filter_transactions_by_period(txns, start_d, end_d)
    if category:
        txns = [t for t in txns if t.get("confirmed_category") == category]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Description", "Amount", "Balance", "Category", "Suggested"])
    for t in txns:
        writer.writerow(
            [
                t["posted_date"],
                t["description"],
                t["amount"],
                t.get("balance") or "",
                t.get("confirmed_category") or "",
                t.get("suggested_category") or "",
            ]
        )

    filename = f"transactions_{start_d.isoformat()}_{end_d.isoformat()}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/finances/income", response_class=HTMLResponse)
def finances_income(
    request: Request,
    period: str = "ytd",
    start: str = Query(default=None),
    end: str = Query(default=None),
):
    """HTMX partial: income by client + invoice summary."""
    start_d, end_d = _period_dates(period, start, end)
    conn = _get_db()
    try:
        revenue = get_revenue_by_client(conn, start=start_d, end=end_d)
        # Invoice status counts
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt, "
            "  COALESCE(SUM(total), 0) AS total "
            "FROM invoice WHERE status != 'VOIDED' "
            "AND invoice_date >= ? AND invoice_date <= ? "
            "GROUP BY status",
            (start_d.isoformat(), end_d.isoformat()),
        ).fetchall()
        invoice_summary = {r["status"]: dict(r) for r in rows}
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="_finances_income.html",
        request=request,
        context={
            "revenue": revenue,
            "invoice_summary": invoice_summary,
            "period": period,
        },
    )


@router.get("/finances/reconciliation", response_class=HTMLResponse)
def finances_reconciliation(
    request: Request,
    year: int = Query(default=None),
    month: int = Query(default=None),
):
    """HTMX partial: monthly reconciliation."""
    today = date.today()
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    conn = _get_db()
    try:
        report = get_monthly_reconciliation(conn, year, month)
    finally:
        conn.close()

    return _templates().TemplateResponse(
        name="_finances_reconciliation.html",
        request=request,
        context={"report": report, "year": year, "month": month},
    )


@router.get("/finances/tax", response_class=HTMLResponse)
def finances_tax(
    request: Request,
    period: str = "ytd",
    start: str = Query(default=None),
    end: str = Query(default=None),
):
    """HTMX partial: tax summary."""
    start_d, end_d = _period_dates(period, start, end)
    s = start_d.isoformat()
    e = end_d.isoformat()

    conn = _get_db()
    try:
        payrolls = list_payroll_runs(conn)
        dist_result = list_distributions(conn)
        est_result = list_estimated_tax_payments(conn)
        sehi_result = list_health_insurance_payments(conn)
    finally:
        conn.close()

    payrolls_f = [p for p in payrolls if s <= p["pay_date"] <= e]
    distributions_f = [d for d in dist_result["distributions"] if s <= d["distribution_date"] <= e]
    est_taxes_f = [
        t for t in est_result["payments"] if t.get("due_date") and s <= t["due_date"] <= e
    ]
    # SEHI coverage_month is YYYY-MM; compare month prefix
    sehi_f = [p for p in sehi_result["payments"] if s[:7] <= p["coverage_month"] <= e[:7]]

    total_salary = sum(float(p["gross_wages"]) for p in payrolls_f)
    total_distributions = sum(float(d["amount"]) for d in distributions_f)
    total_est_taxes = sum(float(t["amount"]) for t in est_taxes_f)
    total_sehi = sum(float(p["premium_amount"]) for p in sehi_f)

    return _templates().TemplateResponse(
        name="_finances_tax.html",
        request=request,
        context={
            "total_salary": total_salary,
            "total_distributions": total_distributions,
            "total_est_taxes": total_est_taxes,
            "total_sehi": total_sehi,
            "payrolls": payrolls_f,
            "est_taxes": est_taxes_f,
            "sehi": sehi_f,
        },
    )
