"""MCP tool definitions and dispatch.

Rules:
  - One tool = one verb = one service-layer call.
  - No business logic here. Parse input, call service, format output.
  - Output is always a JSON string.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date

from mcp.types import Tool

from .config import settings
from .services import (
    admin,
    analytics,
    banking,
    clients,
    expenses,
    payroll,
    projects,
    reconciliation,
    scorp,
    time,
)
from .services.invoicing import (
    create_invoice,
    get_invoice_detail,
    mark_paid,
    render_pdf,
    submit_invoice,
    void_invoice,
)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _json(obj) -> str:
    """Serialize to JSON, handling date/Decimal types."""
    return json.dumps(obj, default=str, indent=2)


def _resolve_client(conn: sqlite3.Connection, identifier) -> int:
    """Resolve a client name or ID to a client_id.

    Accepts int (direct ID), numeric string, or name (case-insensitive
    substring match).
    """
    if identifier is None:
        raise ValueError("client is required")

    # Try as int first
    if isinstance(identifier, int):
        return identifier
    try:
        return int(identifier)
    except (ValueError, TypeError):
        pass

    # Name lookup — exact match first, then case-insensitive contains
    row = conn.execute("SELECT id FROM client WHERE name = ?", (identifier,)).fetchone()
    if row:
        return row["id"]

    rows = conn.execute(
        "SELECT id, name FROM client WHERE LOWER(name) LIKE ?",
        (f"%{identifier.lower()}%",),
    ).fetchall()
    if len(rows) == 1:
        return rows[0]["id"]
    if len(rows) > 1:
        names = ", ".join(r["name"] for r in rows)
        raise ValueError(f"Ambiguous client '{identifier}' — matches: {names}")
    raise ValueError(f"Client '{identifier}' not found")


def _resolve_invoice(conn: sqlite3.Connection, identifier) -> int:
    """Resolve an invoice number or ID to an invoice_id."""
    if identifier is None:
        raise ValueError("invoice is required")

    if isinstance(identifier, int):
        return identifier
    try:
        return int(identifier)
    except (ValueError, TypeError):
        pass

    row = conn.execute("SELECT id FROM invoice WHERE invoice_number = ?", (identifier,)).fetchone()
    if row:
        return row["id"]
    raise ValueError(f"Invoice '{identifier}' not found")


def _parse_date(value: str | None, default: date | None = None) -> date | None:
    """Parse ISO date string, return default if None/empty."""
    if not value:
        return default
    return date.fromisoformat(value)


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

TOOL_DEFS: list[Tool] = [
    # --- Admin ---
    Tool(
        name="get_company",
        description="Get company info (name, address, phone, email). Single-row table.",
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="update_company",
        description="Update company info fields.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Legal name"},
                "display_name": {"type": "string", "description": "Display name (on invoices)"},
                "address": {"type": "string"},
                "phone": {"type": "string"},
                "email": {"type": "string"},
            },
        },
    ),
    Tool(
        name="get_consultant",
        description="Get consultant details. Defaults to the primary consultant if no ID given.",
        inputSchema={
            "type": "object",
            "properties": {
                "consultant_id": {
                    "type": "integer",
                    "description": "Consultant ID (optional — defaults to primary)",
                },
            },
        },
    ),
    Tool(
        name="update_consultant",
        description="Update consultant fields.",
        inputSchema={
            "type": "object",
            "properties": {
                "consultant_id": {"type": "integer", "description": "Consultant ID"},
                "name": {"type": "string"},
                "email": {"type": "string"},
                "address": {"type": "string"},
                "phone": {"type": "string"},
            },
            "required": ["consultant_id"],
        },
    ),
    # --- Clients ---
    Tool(
        name="list_clients",
        description=("List clients with current hourly rate. Returns JSON array."),
        inputSchema={
            "type": "object",
            "properties": {
                "active_only": {
                    "type": "boolean",
                    "description": "Only active clients (default true)",
                    "default": True,
                }
            },
        },
    ),
    Tool(
        name="get_client_detail",
        description=(
            "Full detail for one client: contact info, payment terms, "
            "rate history. Accepts client name or ID."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name (or partial) or ID",
                }
            },
            "required": ["client"],
        },
    ),
    Tool(
        name="create_client",
        description="Create a new client with optional initial hourly rate.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Client name"},
                "invoice_prefix": {
                    "type": "string",
                    "description": "Short prefix for invoice numbers (e.g. 'ACME')",
                },
                "bill_to_address": {"type": "string"},
                "bill_to_emails": {"type": "string"},
                "default_terms": {
                    "type": "string",
                    "description": "Payment terms (default 'Net 30')",
                },
                "payment_method": {"type": "string"},
                "payment_instructions": {"type": "string"},
                "cadence": {
                    "type": "string",
                    "description": "Billing cadence (e.g. 'monthly', 'biweekly')",
                },
                "pdf_filename_prefix": {
                    "type": "string",
                    "description": "Prefix for PDF filenames (e.g. 'Invoice')",
                },
                "hourly_rate": {
                    "type": "string",
                    "description": "Initial hourly rate (e.g. '150.00')",
                },
            },
            "required": ["name", "invoice_prefix"],
        },
    ),
    Tool(
        name="update_client",
        description=(
            "Update client fields. Accepts name or ID. "
            "Rate changes create a new rate row (history preserved)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "name": {"type": "string"},
                "invoice_prefix": {"type": "string"},
                "bill_to_address": {"type": "string"},
                "bill_to_emails": {"type": "string"},
                "default_terms": {"type": "string"},
                "payment_method": {"type": "string"},
                "payment_instructions": {"type": "string"},
                "cadence": {"type": "string"},
                "pdf_filename_prefix": {"type": "string"},
                "active": {"type": "boolean"},
                "hourly_rate": {"type": "string"},
            },
            "required": ["client"],
        },
    ),
    # --- Projects ---
    Tool(
        name="list_projects",
        description="List projects, optionally filtered by client.",
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID (optional filter)",
                },
                "active_only": {
                    "type": "boolean",
                    "description": "Only active projects (default true)",
                    "default": True,
                },
            },
        },
    ),
    Tool(
        name="create_project",
        description="Create a project for a client.",
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "name": {"type": "string", "description": "Project name"},
                "billing_type": {
                    "type": "string",
                    "enum": ["T_AND_M", "FIXED_BID"],
                    "description": "Billing type (default T_AND_M)",
                },
                "quoted_amount": {
                    "type": "string",
                    "description": "Quoted amount for fixed-bid projects",
                },
            },
            "required": ["client", "name"],
        },
    ),
    Tool(
        name="update_project",
        description="Update project fields.",
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {"type": "integer"},
                "name": {"type": "string"},
                "billing_type": {
                    "type": "string",
                    "enum": ["T_AND_M", "FIXED_BID"],
                },
                "quoted_amount": {"type": "string"},
                "active": {"type": "boolean"},
            },
            "required": ["project_id"],
        },
    ),
    # --- Time entries ---
    Tool(
        name="list_time_entries",
        description=(
            "List time entries with filters. Defaults to current month, "
            "all clients, uninvoiced only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "start": {
                    "type": "string",
                    "description": "Start date (ISO, default: first of month)",
                },
                "end": {
                    "type": "string",
                    "description": "End date (ISO, default: today)",
                },
                "invoiced": {
                    "type": "string",
                    "enum": ["yes", "no", "all"],
                    "description": "Filter by invoiced status (default: all)",
                },
            },
        },
    ),
    Tool(
        name="get_unbilled_time",
        description=(
            "Unbilled time summary and entries, optionally for one client. "
            "Returns JSON with summary (per-client totals, hours, dollars, "
            "avg hrs/weekday) and detailed entries."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID (optional)",
                },
            },
        },
    ),
    Tool(
        name="create_time_entry",
        description=("Log a time entry. Defaults to today, billable=true."),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "hours": {
                    "type": "string",
                    "description": "Hours worked (e.g. '3', '1.5')",
                },
                "details": {
                    "type": "string",
                    "description": "What you worked on",
                },
                "entry_date": {
                    "type": "string",
                    "description": "Date (ISO, default: today)",
                },
                "billable": {
                    "type": "boolean",
                    "description": "Billable (default true)",
                    "default": True,
                },
                "project_id": {
                    "type": "integer",
                    "description": "Project ID (optional)",
                },
            },
            "required": ["client", "hours"],
        },
    ),
    Tool(
        name="update_time_entry",
        description=("Update a time entry. Cannot edit invoiced entries."),
        inputSchema={
            "type": "object",
            "properties": {
                "entry_id": {"type": "integer"},
                "entry_date": {"type": "string"},
                "client_id": {"type": "integer"},
                "project_id": {"type": "integer"},
                "hours": {"type": "string"},
                "details": {"type": "string"},
                "billable": {"type": "boolean"},
            },
            "required": ["entry_id"],
        },
    ),
    Tool(
        name="delete_time_entry",
        description=("Delete a time entry. Cannot delete invoiced entries."),
        inputSchema={
            "type": "object",
            "properties": {
                "entry_id": {"type": "integer"},
            },
            "required": ["entry_id"],
        },
    ),
    Tool(
        name="write_off_time_entry",
        description=(
            "Mark an uninvoiced time entry as written off. "
            "Written-off entries are excluded from unbilled views "
            "and invoice creation but preserved in the data."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "entry_id": {"type": "integer"},
            },
            "required": ["entry_id"],
        },
    ),
    Tool(
        name="undo_write_off_time_entry",
        description=("Reverse a write-off, making the entry unbilled again."),
        inputSchema={
            "type": "object",
            "properties": {
                "entry_id": {"type": "integer"},
            },
            "required": ["entry_id"],
        },
    ),
    # --- Expenses ---
    Tool(
        name="list_expenses",
        description=(
            "List expenses with optional filters for client, date range, "
            "billable status, payment source, and category."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "start": {"type": "string", "description": "Start date (ISO)"},
                "end": {"type": "string", "description": "End date (ISO)"},
                "billable": {
                    "type": "string",
                    "enum": ["yes", "no", "all"],
                    "description": "Filter by billable (default: all)",
                },
                "payment_source": {
                    "type": "string",
                    "enum": ["BUSINESS", "PERSONAL", "all"],
                    "description": "Filter by payment source (default: all)",
                },
                "category": {
                    "type": "string",
                    "description": "Filter by category",
                },
            },
        },
    ),
    Tool(
        name="create_expense",
        description=(
            "Record an expense. Categories: advertising, office_supplies, "
            "software, hosting, professional_services, insurance, travel, "
            "meals, education, equipment, phone_internet, "
            "dues_subscriptions, bank_fees, taxes_licenses, other."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "incurred_date": {
                    "type": "string",
                    "description": "Date (ISO, default: today)",
                },
                "amount": {
                    "type": "string",
                    "description": "Amount (e.g. '49.99')",
                },
                "vendor": {"type": "string"},
                "category": {
                    "type": "string",
                    "description": "Expense category (see tool description)",
                },
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID (if billable to client)",
                },
                "project_id": {"type": "integer"},
                "billable": {
                    "type": "boolean",
                    "description": "Billable to client (default false)",
                    "default": False,
                },
                "payment_source": {
                    "type": "string",
                    "enum": ["BUSINESS", "PERSONAL"],
                    "description": "Who paid (default: BUSINESS)",
                },
                "notes": {"type": "string"},
            },
            "required": ["amount"],
        },
    ),
    Tool(
        name="update_expense",
        description="Update an expense. Cannot edit invoiced expenses.",
        inputSchema={
            "type": "object",
            "properties": {
                "expense_id": {"type": "integer"},
                "incurred_date": {"type": "string"},
                "client_id": {"type": "integer"},
                "project_id": {"type": "integer"},
                "vendor": {"type": "string"},
                "category": {"type": "string"},
                "amount": {"type": "string"},
                "billable": {"type": "boolean"},
                "payment_source": {
                    "type": "string",
                    "enum": ["BUSINESS", "PERSONAL"],
                },
                "reimbursed_date": {
                    "type": "string",
                    "description": "Date reimbursed (ISO, for PERSONAL expenses)",
                },
                "notes": {"type": "string"},
            },
            "required": ["expense_id"],
        },
    ),
    Tool(
        name="delete_expense",
        description="Delete an expense. Cannot delete invoiced expenses.",
        inputSchema={
            "type": "object",
            "properties": {
                "expense_id": {"type": "integer"},
            },
            "required": ["expense_id"],
        },
    ),
    # --- Reimbursements ---
    Tool(
        name="get_unreimbursed_expenses",
        description=(
            "List PERSONAL expenses that have not yet been reimbursed. "
            "Returns expenses with running total."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "consultant_id": {
                    "type": "integer",
                    "description": "Filter by consultant (optional, defaults to all)",
                },
            },
        },
    ),
    Tool(
        name="record_reimbursement",
        description=(
            "Batch-mark PERSONAL expenses as reimbursed. "
            "Pass a list of expense IDs. All must be PERSONAL and unreimbursed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "expense_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "List of expense IDs to reimburse",
                },
                "reimbursed_date": {
                    "type": "string",
                    "description": "Reimbursement date (ISO, default: today)",
                },
            },
            "required": ["expense_ids"],
        },
    ),
    # --- Invoices ---
    Tool(
        name="get_invoice_status_summary",
        description=(
            "One-line status per invoice, most recent first. Includes client name, total, hours."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "include_voided": {
                    "type": "boolean",
                    "description": "Include voided invoices (default false)",
                    "default": False,
                }
            },
        },
    ),
    Tool(
        name="get_invoice_detail",
        description=(
            "Full invoice detail: lines, client, payment info. Accepts invoice number or ID."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "invoice": {
                    "type": ["string", "integer"],
                    "description": "Invoice number (e.g. 'ACME-2026-03-31') or ID",
                }
            },
            "required": ["invoice"],
        },
    ),
    Tool(
        name="create_invoice",
        description=(
            "Create an invoice from unbilled time entries in a date range. "
            "Returns DRAFT invoice — use submit_invoice to finalize."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID",
                },
                "period_start": {
                    "type": "string",
                    "description": "Period start date (ISO)",
                },
                "period_end": {
                    "type": "string",
                    "description": "Period end date (ISO)",
                },
                "notes": {
                    "type": "string",
                    "description": "Notes to client (optional)",
                },
            },
            "required": ["client", "period_start", "period_end"],
        },
    ),
    Tool(
        name="submit_invoice",
        description="Transition invoice from DRAFT to SUBMITTED.",
        inputSchema={
            "type": "object",
            "properties": {
                "invoice": {
                    "type": ["string", "integer"],
                    "description": "Invoice number or ID",
                }
            },
            "required": ["invoice"],
        },
    ),
    Tool(
        name="mark_invoice_paid",
        description="Mark a SUBMITTED invoice as PAID.",
        inputSchema={
            "type": "object",
            "properties": {
                "invoice": {
                    "type": ["string", "integer"],
                    "description": "Invoice number or ID",
                },
                "payment_date": {
                    "type": "string",
                    "description": "Date payment received (ISO, default: today)",
                },
                "reference": {
                    "type": "string",
                    "description": "Payment reference (check #, ACH ref, etc.)",
                },
            },
            "required": ["invoice"],
        },
    ),
    Tool(
        name="void_invoice",
        description=("Void an invoice. Unlinks time entries so they can be rebilled."),
        inputSchema={
            "type": "object",
            "properties": {
                "invoice": {
                    "type": ["string", "integer"],
                    "description": "Invoice number or ID",
                }
            },
            "required": ["invoice"],
        },
    ),
    Tool(
        name="render_invoice_pdf",
        description=("Generate (or regenerate) the PDF for an invoice. Returns the file path."),
        inputSchema={
            "type": "object",
            "properties": {
                "invoice": {
                    "type": ["string", "integer"],
                    "description": "Invoice number or ID",
                }
            },
            "required": ["invoice"],
        },
    ),
    # --- Analytics ---
    Tool(
        name="get_dashboard_stats",
        description=(
            "Dashboard summary: total hours, revenue, expenses, "
            "weekly average, uninvoiced amounts. "
            "Periods: ytd, mtd, q1-q4, last_year, all."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "description": "Time period (default: ytd)",
                    "enum": [
                        "ytd",
                        "mtd",
                        "q1",
                        "q2",
                        "q3",
                        "q4",
                        "last_year",
                        "all",
                    ],
                },
                "client_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Filter to specific client IDs",
                },
            },
        },
    ),
    Tool(
        name="get_revenue_by_client",
        description=(
            "Revenue breakdown by client for a date range. "
            "Computed from hours × rate (work performed)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "start": {
                    "type": "string",
                    "description": "Start date (ISO, default: Jan 1 this year)",
                },
                "end": {
                    "type": "string",
                    "description": "End date (ISO, default: today)",
                },
            },
        },
    ),
    Tool(
        name="get_effective_rate",
        description=(
            "Effective hourly rate = total revenue / total hours. "
            "Optionally per-client. Shows blended rate across work."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID (optional — omit for overall)",
                },
                "start": {
                    "type": "string",
                    "description": "Start date (ISO, default: Jan 1 this year)",
                },
                "end": {
                    "type": "string",
                    "description": "End date (ISO, default: today)",
                },
            },
        },
    ),
    Tool(
        name="get_pnl_summary",
        description=(
            "Profit & loss summary: revenue (from invoices) minus expenses, "
            "with breakdowns by invoice status and expense category."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "start": {
                    "type": "string",
                    "description": "Start date (ISO, default: Jan 1 this year)",
                },
                "end": {
                    "type": "string",
                    "description": "End date (ISO, default: today)",
                },
            },
        },
    ),
    # --- Payroll ---
    Tool(
        name="record_payroll_run",
        description=(
            "Record a payroll run. All money amounts as strings "
            "(e.g. '16000.00'). Use tax_year to explicitly set the tax year."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "pay_date": {"type": "string", "description": "Pay date (ISO)"},
                "period_start": {"type": "string", "description": "Pay period start (ISO)"},
                "period_end": {"type": "string", "description": "Pay period end (ISO)"},
                "gross_wages": {"type": "string", "description": "Gross wages amount"},
                "employee_fica": {
                    "type": "string",
                    "description": "Employee FICA withheld (7.65%)",
                },
                "employer_fica": {
                    "type": "string",
                    "description": "Employer FICA (7.65%)",
                },
                "federal_withholding": {
                    "type": "string",
                    "description": "Federal income tax withheld",
                },
                "state_withholding": {"type": "string", "description": "State income tax withheld"},
                "net_pay": {"type": "string", "description": "Net pay (deposited to employee)"},
                "tax_year": {"type": "integer", "description": "Tax year (e.g. 2026)"},
                "sehi_w2_amount": {
                    "type": "string",
                    "description": "SEHI amount included in W-2 Box 1 (optional)",
                },
                "retirement_employee_deferral": {
                    "type": "string",
                    "description": "Employee retirement deferral, Solo 401k only (optional)",
                },
                "provider_run_id": {
                    "type": "string",
                    "description": "Payroll provider run ID for dedup (optional)",
                },
                "notes": {"type": "string", "description": "Optional notes"},
            },
            "required": [
                "pay_date",
                "period_start",
                "period_end",
                "gross_wages",
                "employee_fica",
                "employer_fica",
                "federal_withholding",
                "state_withholding",
                "net_pay",
                "tax_year",
            ],
        },
    ),
    Tool(
        name="list_payroll_runs",
        description="List payroll runs, optionally filtered by tax year or date range.",
        inputSchema={
            "type": "object",
            "properties": {
                "tax_year": {"type": "integer", "description": "Filter by tax year"},
                "start": {"type": "string", "description": "Filter pay_date >= start (ISO)"},
                "end": {"type": "string", "description": "Filter pay_date <= end (ISO)"},
            },
        },
    ),
    # --- Distributions ---
    Tool(
        name="record_distribution",
        description=("Record a shareholder distribution. Amount as string (e.g. '5000.00')."),
        inputSchema={
            "type": "object",
            "properties": {
                "distribution_date": {
                    "type": "string",
                    "description": "Distribution date (ISO)",
                },
                "amount": {"type": "string", "description": "Distribution amount"},
                "tax_year": {"type": "integer", "description": "Tax year (e.g. 2026)"},
                "notes": {"type": "string", "description": "Optional notes"},
            },
            "required": ["distribution_date", "amount", "tax_year"],
        },
    ),
    Tool(
        name="list_distributions",
        description=(
            "List shareholder distributions with running cumulative total. "
            "Optionally filter by tax year."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "tax_year": {"type": "integer", "description": "Filter by tax year"},
            },
        },
    ),
    Tool(
        name="delete_distribution",
        description="Delete a distribution by ID.",
        inputSchema={
            "type": "object",
            "properties": {
                "distribution_id": {"type": "integer"},
            },
            "required": ["distribution_id"],
        },
    ),
    # --- Health Insurance ---
    Tool(
        name="record_health_insurance_payment",
        description=(
            "Record a monthly health insurance (SEHI) payment. coverage_month as YYYY-MM. "
            "Amount as string."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "coverage_month": {
                    "type": "string",
                    "description": "Coverage month (YYYY-MM)",
                },
                "premium_amount": {
                    "type": "string",
                    "description": "Premium amount",
                },
                "tax_year": {"type": "integer", "description": "Tax year"},
                "business_to_personal_transfer_date": {
                    "type": "string",
                    "description": "Date business transferred to personal (ISO, optional)",
                },
                "provider_pay_date": {
                    "type": "string",
                    "description": "Insurance provider payment date (ISO, optional)",
                },
                "provider_confirmation_ref": {
                    "type": "string",
                    "description": "Insurance provider confirmation reference (optional)",
                },
                "notes": {"type": "string", "description": "Optional notes"},
            },
            "required": ["coverage_month", "premium_amount", "tax_year"],
        },
    ),
    Tool(
        name="list_health_insurance_payments",
        description="List health insurance payments with annual total. Filter by tax year.",
        inputSchema={
            "type": "object",
            "properties": {
                "tax_year": {"type": "integer", "description": "Filter by tax year"},
            },
        },
    ),
    Tool(
        name="delete_health_insurance_payment",
        description="Delete a health insurance payment by ID.",
        inputSchema={
            "type": "object",
            "properties": {
                "payment_id": {"type": "integer"},
            },
            "required": ["payment_id"],
        },
    ),
    # --- Estimated Tax Payments ---
    Tool(
        name="record_estimated_tax_payment",
        description=(
            "Record an estimated tax payment. Jurisdiction: FEDERAL or IL. "
            "Quarter: Q1-Q4. Amount as string."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "jurisdiction": {
                    "type": "string",
                    "enum": ["FEDERAL", "IL"],
                    "description": "Tax jurisdiction",
                },
                "tax_year": {"type": "integer", "description": "Tax year"},
                "quarter": {
                    "type": "string",
                    "enum": ["Q1", "Q2", "Q3", "Q4"],
                    "description": "Tax quarter",
                },
                "due_date": {
                    "type": "string",
                    "description": "Payment due date (ISO)",
                },
                "amount": {"type": "string", "description": "Payment amount"},
                "paid_date": {
                    "type": "string",
                    "description": "Actual payment date (ISO, optional)",
                },
                "confirmation_ref": {
                    "type": "string",
                    "description": "Payment confirmation reference (optional)",
                },
                "notes": {"type": "string", "description": "Optional notes"},
            },
            "required": [
                "jurisdiction",
                "tax_year",
                "quarter",
                "due_date",
                "amount",
            ],
        },
    ),
    Tool(
        name="list_estimated_tax_payments",
        description=(
            "List estimated tax payments with totals by jurisdiction. "
            "Optionally filter by tax year and/or jurisdiction."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "tax_year": {"type": "integer", "description": "Filter by tax year"},
                "jurisdiction": {
                    "type": "string",
                    "enum": ["FEDERAL", "IL"],
                    "description": "Filter by jurisdiction",
                },
            },
        },
    ),
    Tool(
        name="delete_estimated_tax_payment",
        description="Delete an estimated tax payment by ID.",
        inputSchema={
            "type": "object",
            "properties": {
                "payment_id": {"type": "integer"},
            },
            "required": ["payment_id"],
        },
    ),
    # --- Bank Transactions ---
    Tool(
        name="import_bank_transactions",
        description=(
            "Import bank transactions from a Chase CSV export. "
            "Deduplicates automatically — safe to re-import. "
            "File should be in data/imports/."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Path to Chase CSV file",
                },
            },
            "required": ["file_path"],
        },
    ),
    Tool(
        name="import_bank_transactions_csv",
        description=(
            "Import bank transactions from Chase CSV content passed as a string. "
            "Use this when the CSV is uploaded or pasted in Claude. "
            "Same dedup as file-based import — safe to re-import."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "csv_content": {
                    "type": "string",
                    "description": "Raw CSV content (with headers)",
                },
                "source_name": {
                    "type": "string",
                    "description": "Label for the import source (default: 'paste')",
                },
            },
            "required": ["csv_content"],
        },
    ),
    Tool(
        name="list_bank_transactions",
        description=(
            "List bank transactions. Filter by month (YYYY-MM), tax year, or unreconciled only."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "month": {
                    "type": "string",
                    "description": "Filter by month (YYYY-MM)",
                },
                "tax_year": {
                    "type": "integer",
                    "description": "Filter by tax year",
                },
                "unreconciled_only": {
                    "type": "boolean",
                    "description": "Only show uncategorized transactions",
                },
            },
        },
    ),
    Tool(
        name="categorize_bank_transaction",
        description=(
            "Set category and optional entity match on a bank transaction. "
            "Entity types: payroll_run, distribution, expense, "
            "health_insurance_payment, estimated_tax_payment, "
            "invoice, transfer, other."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "transaction_id": {
                    "type": "integer",
                    "description": "Bank transaction ID",
                },
                "category": {
                    "type": "string",
                    "description": "Category label (e.g. 'payroll', 'distribution')",
                },
                "matched_entity_type": {
                    "type": "string",
                    "description": "Entity type to link (optional)",
                },
                "matched_entity_id": {
                    "type": "integer",
                    "description": "Entity ID to link (optional)",
                },
                "notes": {
                    "type": "string",
                    "description": "Optional notes",
                },
            },
            "required": ["transaction_id", "category"],
        },
    ),
    Tool(
        name="batch_categorize_bank_transactions",
        description=(
            "Categorize multiple bank transactions in one call (all-or-nothing). "
            "Much faster than calling categorize_bank_transaction repeatedly. "
            "Each item needs transaction_id and category; optionally "
            "matched_entity_type, matched_entity_id, and notes."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "categorizations": {
                    "type": "array",
                    "description": "Array of categorization objects",
                    "items": {
                        "type": "object",
                        "properties": {
                            "transaction_id": {
                                "type": "integer",
                                "description": "Bank transaction ID",
                            },
                            "category": {
                                "type": "string",
                                "description": "Category label",
                            },
                            "matched_entity_type": {
                                "type": "string",
                                "description": "Entity type to link (optional)",
                            },
                            "matched_entity_id": {
                                "type": "integer",
                                "description": "Entity ID to link (optional)",
                            },
                            "notes": {
                                "type": "string",
                                "description": "Optional notes",
                            },
                        },
                        "required": ["transaction_id", "category"],
                    },
                },
            },
            "required": ["categorizations"],
        },
    ),
    Tool(
        name="create_expense_from_bank_transaction",
        description=(
            "Create an expense from a bank transaction and link them. "
            "Pulls date and amount from the transaction. "
            "Categories: advertising, office_supplies, software, hosting, "
            "professional_services, insurance, travel, meals, education, "
            "equipment, phone_internet, dues_subscriptions, bank_fees, "
            "taxes_licenses, other."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "transaction_id": {
                    "type": "integer",
                    "description": "Bank transaction ID",
                },
                "category": {
                    "type": "string",
                    "description": "Expense category",
                },
                "vendor": {
                    "type": "string",
                    "description": "Vendor name (optional)",
                },
                "client": {
                    "type": ["string", "integer"],
                    "description": "Client name or ID if billable (optional)",
                },
                "project_id": {
                    "type": "integer",
                    "description": "Project ID (optional)",
                },
                "billable": {
                    "type": "boolean",
                    "description": "Billable to client (default false)",
                },
                "payment_source": {
                    "type": "string",
                    "enum": ["BUSINESS", "PERSONAL"],
                    "description": "Who paid (default BUSINESS)",
                },
                "notes": {
                    "type": "string",
                    "description": "Optional notes",
                },
            },
            "required": ["transaction_id", "category"],
        },
    ),
    Tool(
        name="get_unreconciled_bank_transactions",
        description=(
            "Get uncategorized bank transactions with debit/credit totals. "
            "Optionally filter by month (YYYY-MM)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "month": {
                    "type": "string",
                    "description": "Filter by month (YYYY-MM)",
                },
            },
        },
    ),
    # --- Auto-Categorization ---
    Tool(
        name="list_auto_categorize_rules",
        description=(
            "List the current auto-categorization rules used during bank "
            "transaction import. Each rule has a regex pattern, category, "
            "and optional matched_entity_type."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    Tool(
        name="suggest_categories",
        description=(
            "Run auto-categorization rules against uncategorized transactions. "
            "Returns suggestions without applying them — use "
            "batch_categorize_bank_transactions to apply. "
            "Optionally pass transaction_ids to check specific ones."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "transaction_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "Specific transaction IDs to check (optional)",
                },
            },
        },
    ),
    # --- Reconciliation ---
    Tool(
        name="get_monthly_reconciliation",
        description=(
            "Monthly reconciliation report: bank transactions vs. payroll, "
            "distributions, health insurance, estimated taxes, and expenses. "
            "Shows cash flow summary, categorized vs. uncategorized "
            "transactions, and payroll matching status."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "year": {"type": "integer", "description": "Year (e.g. 2026)"},
                "month": {
                    "type": "integer",
                    "description": "Month (1-12)",
                },
            },
            "required": ["year", "month"],
        },
    ),
]


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


async def dispatch(name: str, arguments: dict) -> str:
    """Route tool call to handler. Returns JSON string."""
    handler = _HANDLERS.get(name)
    if not handler:
        return _json({"error": f"unknown tool: {name}"})
    try:
        return handler(arguments)
    except (ValueError, KeyError) as exc:
        return _json({"error": str(exc)})


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def _handle_get_company(args: dict) -> str:
    conn = _conn()
    try:
        result = admin.get_company(conn)
        return _json(result)
    finally:
        conn.close()


def _handle_update_company(args: dict) -> str:
    conn = _conn()
    try:
        result = admin.update_company(conn, **args)
        return _json(result)
    finally:
        conn.close()


def _handle_get_consultant(args: dict) -> str:
    conn = _conn()
    try:
        consultant_id = args.get("consultant_id")
        if consultant_id:
            result = admin.get_consultant(conn, consultant_id)
        else:
            result = admin.get_default_consultant(conn)
        return _json(result)
    finally:
        conn.close()


def _handle_update_consultant(args: dict) -> str:
    conn = _conn()
    try:
        consultant_id = args.pop("consultant_id")
        result = admin.update_consultant(conn, consultant_id, **args)
        return _json(result)
    finally:
        conn.close()


def _handle_list_clients(args: dict) -> str:
    conn = _conn()
    try:
        result = clients.list_clients(conn, active_only=args.get("active_only", True))
        return _json(result)
    finally:
        conn.close()


def _handle_get_client_detail(args: dict) -> str:
    conn = _conn()
    try:
        client_id = _resolve_client(conn, args["client"])
        result = clients.get_client_detail(conn, client_id)
        return _json(result)
    finally:
        conn.close()


def _handle_create_client(args: dict) -> str:
    conn = _conn()
    try:
        result = clients.create_client(
            conn,
            name=args["name"],
            invoice_prefix=args["invoice_prefix"],
            bill_to_address=args.get("bill_to_address"),
            bill_to_emails=args.get("bill_to_emails"),
            default_terms=args.get("default_terms", "Net 30"),
            payment_method=args.get("payment_method"),
            payment_instructions=args.get("payment_instructions"),
            cadence=args.get("cadence"),
            pdf_filename_prefix=args.get("pdf_filename_prefix"),
            hourly_rate=args.get("hourly_rate"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_update_client(args: dict) -> str:
    conn = _conn()
    try:
        client_id = _resolve_client(conn, args.pop("client"))
        result = clients.update_client(conn, client_id, **args)
        return _json(result)
    finally:
        conn.close()


def _handle_list_projects(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        result = projects.list_projects(
            conn,
            client_id=client_id,
            active_only=args.get("active_only", True),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_create_project(args: dict) -> str:
    conn = _conn()
    try:
        client_id = _resolve_client(conn, args["client"])
        result = projects.create_project(
            conn,
            client_id=client_id,
            name=args["name"],
            billing_type=args.get("billing_type", "T_AND_M"),
            quoted_amount=args.get("quoted_amount"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_update_project(args: dict) -> str:
    conn = _conn()
    try:
        fields = {k: v for k, v in args.items() if k != "project_id"}
        result = projects.update_project(conn, args["project_id"], **fields)
        return _json(result)
    finally:
        conn.close()


def _handle_list_time_entries(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])

        today = date.today()
        start = _parse_date(args.get("start"), today.replace(day=1))
        end = _parse_date(args.get("end"), today)

        result = time.list_time_entries(
            conn,
            client_id=client_id,
            start=start,
            end=end,
            invoiced=args.get("invoiced", "all"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_unbilled_time(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        entries = time.list_time_entries(conn, client_id=client_id, invoiced="no")
        summary = time.get_unbilled_summary(conn, client_id=client_id)
        return _json({"summary": summary, "entries": entries})
    finally:
        conn.close()


def _handle_create_time_entry(args: dict) -> str:
    conn = _conn()
    try:
        client_id = _resolve_client(conn, args["client"])
        entry_date = _parse_date(args.get("entry_date"), date.today())
        result = time.create_time_entry(
            conn,
            entry_date=entry_date,
            client_id=client_id,
            hours=args["hours"],
            details=args.get("details"),
            billable=args.get("billable", True),
            project_id=args.get("project_id"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_update_time_entry(args: dict) -> str:
    conn = _conn()
    try:
        fields = {k: v for k, v in args.items() if k != "entry_id"}
        if "entry_date" in fields:
            fields["entry_date"] = _parse_date(fields["entry_date"])
        result = time.update_time_entry(conn, args["entry_id"], **fields)
        return _json(result)
    finally:
        conn.close()


def _handle_delete_time_entry(args: dict) -> str:
    conn = _conn()
    try:
        time.delete_time_entry(conn, args["entry_id"])
        return _json({"deleted": args["entry_id"]})
    finally:
        conn.close()


def _handle_write_off_time_entry(args: dict) -> str:
    conn = _conn()
    try:
        result = time.write_off_time_entry(conn, args["entry_id"])
        return _json(result)
    finally:
        conn.close()


def _handle_undo_write_off_time_entry(args: dict) -> str:
    conn = _conn()
    try:
        result = time.undo_write_off_time_entry(conn, args["entry_id"])
        return _json(result)
    finally:
        conn.close()


def _handle_list_expenses(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        result = expenses.list_expenses(
            conn,
            client_id=client_id,
            start=_parse_date(args.get("start")),
            end=_parse_date(args.get("end")),
            billable=args.get("billable", "all"),
            payment_source=args.get("payment_source", "all"),
            category=args.get("category"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_create_expense(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        result = expenses.create_expense(
            conn,
            incurred_date=_parse_date(args.get("incurred_date"), date.today()),
            amount=args["amount"],
            client_id=client_id,
            project_id=args.get("project_id"),
            vendor=args.get("vendor"),
            category=args.get("category"),
            billable=args.get("billable", False),
            payment_source=args.get("payment_source", "BUSINESS"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_update_expense(args: dict) -> str:
    conn = _conn()
    try:
        fields = {k: v for k, v in args.items() if k != "expense_id"}
        if "incurred_date" in fields:
            fields["incurred_date"] = _parse_date(fields["incurred_date"])
        if "reimbursed_date" in fields:
            fields["reimbursed_date"] = _parse_date(fields["reimbursed_date"])
        result = expenses.update_expense(conn, args["expense_id"], **fields)
        return _json(result)
    finally:
        conn.close()


def _handle_delete_expense(args: dict) -> str:
    conn = _conn()
    try:
        expenses.delete_expense(conn, args["expense_id"])
        return _json({"deleted": args["expense_id"]})
    finally:
        conn.close()


def _handle_get_unreimbursed_expenses(args: dict) -> str:
    conn = _conn()
    try:
        result = expenses.get_unreimbursed_expenses(
            conn,
            consultant_id=args.get("consultant_id"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_record_reimbursement(args: dict) -> str:
    conn = _conn()
    try:
        result = expenses.record_reimbursement(
            conn,
            expense_ids=args["expense_ids"],
            reimbursed_date=_parse_date(args.get("reimbursed_date")),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_invoice_status_summary(args: dict) -> str:
    conn = _conn()
    try:
        include_voided = args.get("include_voided", False)
        void_filter = "" if include_voided else "WHERE i.status != 'VOIDED'"
        rows = conn.execute(
            "SELECT i.*, c.name AS client_name, "
            "  (SELECT ROUND(COALESCE(SUM(te.hours), 0), 2) "
            "   FROM time_entry te WHERE te.invoice_id = i.id) AS hours "
            f"FROM invoice i JOIN client c ON i.client_id = c.id "
            f"{void_filter} "
            "ORDER BY i.invoice_date DESC"
        ).fetchall()
        return _json([dict(r) for r in rows])
    finally:
        conn.close()


def _handle_get_invoice_detail(args: dict) -> str:
    conn = _conn()
    try:
        invoice_id = _resolve_invoice(conn, args["invoice"])
        result = get_invoice_detail(conn, invoice_id)
        return _json(result)
    finally:
        conn.close()


def _handle_create_invoice(args: dict) -> str:
    conn = _conn()
    try:
        client_id = _resolve_client(conn, args["client"])
        result = create_invoice(
            conn,
            client_id,
            date.fromisoformat(args["period_start"]),
            date.fromisoformat(args["period_end"]),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_submit_invoice(args: dict) -> str:
    conn = _conn()
    try:
        invoice_id = _resolve_invoice(conn, args["invoice"])
        submit_invoice(conn, invoice_id)
        return _json({"submitted": invoice_id})
    finally:
        conn.close()


def _handle_mark_invoice_paid(args: dict) -> str:
    conn = _conn()
    try:
        invoice_id = _resolve_invoice(conn, args["invoice"])
        payment_date = _parse_date(args.get("payment_date"), date.today())
        mark_paid(
            conn,
            invoice_id,
            payment_date,
            reference=args.get("reference"),
        )
        return _json(
            {
                "paid": invoice_id,
                "payment_date": payment_date.isoformat(),
            }
        )
    finally:
        conn.close()


def _handle_void_invoice(args: dict) -> str:
    conn = _conn()
    try:
        invoice_id = _resolve_invoice(conn, args["invoice"])
        void_invoice(conn, invoice_id)
        return _json({"voided": invoice_id})
    finally:
        conn.close()


def _handle_render_invoice_pdf(args: dict) -> str:
    conn = _conn()
    try:
        invoice_id = _resolve_invoice(conn, args["invoice"])
        pdf_path = render_pdf(conn, invoice_id)
        return _json({"invoice_id": invoice_id, "pdf_path": pdf_path})
    finally:
        conn.close()


def _handle_get_dashboard_stats(args: dict) -> str:
    conn = _conn()
    try:
        result = analytics.get_dashboard_stats(
            conn,
            period=args.get("period", "ytd"),
            client_ids=args.get("client_ids"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_revenue_by_client(args: dict) -> str:
    conn = _conn()
    try:
        result = analytics.get_revenue_by_client(
            conn,
            start=_parse_date(args.get("start")),
            end=_parse_date(args.get("end")),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_effective_rate(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        result = analytics.get_effective_rate(
            conn,
            client_id=client_id,
            start=_parse_date(args.get("start")),
            end=_parse_date(args.get("end")),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_pnl_summary(args: dict) -> str:
    conn = _conn()
    try:
        result = analytics.get_pnl_summary(
            conn,
            start=_parse_date(args.get("start")),
            end=_parse_date(args.get("end")),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_record_payroll_run(args: dict) -> str:
    conn = _conn()
    try:
        result = payroll.record_payroll_run(
            conn,
            pay_date=date.fromisoformat(args["pay_date"]),
            period_start=date.fromisoformat(args["period_start"]),
            period_end=date.fromisoformat(args["period_end"]),
            gross_wages=args["gross_wages"],
            employee_fica=args["employee_fica"],
            employer_fica=args["employer_fica"],
            federal_withholding=args["federal_withholding"],
            state_withholding=args["state_withholding"],
            net_pay=args["net_pay"],
            tax_year=args["tax_year"],
            sehi_w2_amount=args.get("sehi_w2_amount"),
            retirement_employee_deferral=args.get("retirement_employee_deferral"),
            provider_run_id=args.get("provider_run_id"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_payroll_runs(args: dict) -> str:
    conn = _conn()
    try:
        result = payroll.list_payroll_runs(
            conn,
            tax_year=args.get("tax_year"),
            period_start=_parse_date(args.get("start")),
            period_end=_parse_date(args.get("end")),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_import_bank_transactions(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.import_bank_transactions(conn, args["file_path"])
        return _json(result)
    finally:
        conn.close()


def _handle_import_bank_transactions_csv(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.import_bank_transactions_csv(
            conn,
            args["csv_content"],
            source_name=args.get("source_name", "paste"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_bank_transactions(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.list_bank_transactions(
            conn,
            month=args.get("month"),
            tax_year=args.get("tax_year"),
            unreconciled_only=args.get("unreconciled_only", False),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_categorize_bank_transaction(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.categorize_bank_transaction(
            conn,
            args["transaction_id"],
            args["category"],
            matched_entity_type=args.get("matched_entity_type"),
            matched_entity_id=args.get("matched_entity_id"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_batch_categorize_bank_transactions(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.batch_categorize_bank_transactions(conn, args["categorizations"])
        return _json(result)
    finally:
        conn.close()


def _handle_create_expense_from_bank_transaction(args: dict) -> str:
    conn = _conn()
    try:
        client_id = None
        if args.get("client"):
            client_id = _resolve_client(conn, args["client"])
        result = banking.create_expense_from_bank_transaction(
            conn,
            args["transaction_id"],
            args["category"],
            vendor=args.get("vendor"),
            client_id=client_id,
            project_id=args.get("project_id"),
            billable=args.get("billable", False),
            payment_source=args.get("payment_source", "BUSINESS"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_unreconciled_bank_transactions(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.get_unreconciled_bank_transactions(
            conn,
            month=args.get("month"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_auto_categorize_rules(args: dict) -> str:
    return _json(banking.list_auto_categorize_rules())


def _handle_suggest_categories(args: dict) -> str:
    conn = _conn()
    try:
        result = banking.suggest_categories(
            conn,
            transaction_ids=args.get("transaction_ids"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_get_monthly_reconciliation(args: dict) -> str:
    conn = _conn()
    try:
        result = reconciliation.get_monthly_reconciliation(
            conn,
            args["year"],
            args["month"],
        )
        return _json(result)
    finally:
        conn.close()


def _handle_record_distribution(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.record_distribution(
            conn,
            distribution_date=date.fromisoformat(args["distribution_date"]),
            amount=args["amount"],
            tax_year=args["tax_year"],
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_distributions(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.list_distributions(
            conn,
            tax_year=args.get("tax_year"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_delete_distribution(args: dict) -> str:
    conn = _conn()
    try:
        scorp.delete_distribution(conn, args["distribution_id"])
        return _json({"deleted": args["distribution_id"]})
    finally:
        conn.close()


def _handle_record_health_insurance_payment(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.record_health_insurance_payment(
            conn,
            coverage_month=args["coverage_month"],
            premium_amount=args["premium_amount"],
            tax_year=args["tax_year"],
            business_to_personal_transfer_date=_parse_date(
                args.get("business_to_personal_transfer_date")
            ),
            provider_pay_date=_parse_date(args.get("provider_pay_date")),
            provider_confirmation_ref=args.get("provider_confirmation_ref"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_health_insurance_payments(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.list_health_insurance_payments(
            conn,
            tax_year=args.get("tax_year"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_delete_health_insurance_payment(args: dict) -> str:
    conn = _conn()
    try:
        scorp.delete_health_insurance_payment(conn, args["payment_id"])
        return _json({"deleted": args["payment_id"]})
    finally:
        conn.close()


def _handle_record_estimated_tax_payment(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.record_estimated_tax_payment(
            conn,
            jurisdiction=args["jurisdiction"],
            tax_year=args["tax_year"],
            quarter=args["quarter"],
            due_date=date.fromisoformat(args["due_date"]),
            amount=args["amount"],
            paid_date=_parse_date(args.get("paid_date")),
            confirmation_ref=args.get("confirmation_ref"),
            notes=args.get("notes"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_list_estimated_tax_payments(args: dict) -> str:
    conn = _conn()
    try:
        result = scorp.list_estimated_tax_payments(
            conn,
            tax_year=args.get("tax_year"),
            jurisdiction=args.get("jurisdiction"),
        )
        return _json(result)
    finally:
        conn.close()


def _handle_delete_estimated_tax_payment(args: dict) -> str:
    conn = _conn()
    try:
        scorp.delete_estimated_tax_payment(conn, args["payment_id"])
        return _json({"deleted": args["payment_id"]})
    finally:
        conn.close()


# Handler lookup table
_HANDLERS = {
    "get_company": _handle_get_company,
    "update_company": _handle_update_company,
    "get_consultant": _handle_get_consultant,
    "update_consultant": _handle_update_consultant,
    "list_clients": _handle_list_clients,
    "get_client_detail": _handle_get_client_detail,
    "create_client": _handle_create_client,
    "update_client": _handle_update_client,
    "list_projects": _handle_list_projects,
    "create_project": _handle_create_project,
    "update_project": _handle_update_project,
    "list_time_entries": _handle_list_time_entries,
    "get_unbilled_time": _handle_get_unbilled_time,
    "create_time_entry": _handle_create_time_entry,
    "update_time_entry": _handle_update_time_entry,
    "delete_time_entry": _handle_delete_time_entry,
    "write_off_time_entry": _handle_write_off_time_entry,
    "undo_write_off_time_entry": _handle_undo_write_off_time_entry,
    "list_expenses": _handle_list_expenses,
    "create_expense": _handle_create_expense,
    "update_expense": _handle_update_expense,
    "delete_expense": _handle_delete_expense,
    "get_unreimbursed_expenses": _handle_get_unreimbursed_expenses,
    "record_reimbursement": _handle_record_reimbursement,
    "get_invoice_status_summary": _handle_get_invoice_status_summary,
    "get_invoice_detail": _handle_get_invoice_detail,
    "create_invoice": _handle_create_invoice,
    "submit_invoice": _handle_submit_invoice,
    "mark_invoice_paid": _handle_mark_invoice_paid,
    "void_invoice": _handle_void_invoice,
    "render_invoice_pdf": _handle_render_invoice_pdf,
    "get_dashboard_stats": _handle_get_dashboard_stats,
    "get_revenue_by_client": _handle_get_revenue_by_client,
    "get_effective_rate": _handle_get_effective_rate,
    "get_pnl_summary": _handle_get_pnl_summary,
    "record_payroll_run": _handle_record_payroll_run,
    "list_payroll_runs": _handle_list_payroll_runs,
    "record_distribution": _handle_record_distribution,
    "list_distributions": _handle_list_distributions,
    "record_health_insurance_payment": _handle_record_health_insurance_payment,
    "list_health_insurance_payments": _handle_list_health_insurance_payments,
    "record_estimated_tax_payment": _handle_record_estimated_tax_payment,
    "list_estimated_tax_payments": _handle_list_estimated_tax_payments,
    "delete_distribution": _handle_delete_distribution,
    "delete_health_insurance_payment": _handle_delete_health_insurance_payment,
    "delete_estimated_tax_payment": _handle_delete_estimated_tax_payment,
    "import_bank_transactions": _handle_import_bank_transactions,
    "import_bank_transactions_csv": _handle_import_bank_transactions_csv,
    "list_bank_transactions": _handle_list_bank_transactions,
    "categorize_bank_transaction": _handle_categorize_bank_transaction,
    "batch_categorize_bank_transactions": _handle_batch_categorize_bank_transactions,
    "create_expense_from_bank_transaction": _handle_create_expense_from_bank_transaction,
    "get_monthly_reconciliation": _handle_get_monthly_reconciliation,
    "get_unreconciled_bank_transactions": _handle_get_unreconciled_bank_transactions,
    "list_auto_categorize_rules": _handle_list_auto_categorize_rules,
    "suggest_categories": _handle_suggest_categories,
}
