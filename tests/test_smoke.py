"""Smoke tests — skeleton is alive."""

from fastapi.testclient import TestClient

from app.main import app


def test_health():
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_index_renders(tmp_path, monkeypatch):
    import sqlite3
    from pathlib import Path

    from app.config import settings

    db_path = str(tmp_path / "test.db")
    monkeypatch.setattr(settings, "db_path", db_path)

    # Create minimal schema so the index route can query clients
    conn = sqlite3.connect(db_path)
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    for sql_file in sorted(migrations_dir.glob("*.sql")):
        conn.executescript(sql_file.read_text())
    conn.commit()
    conn.close()

    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "solobooks" in r.text


def test_mcp_tools_declared():
    from app import mcp_tools

    names = {t.name for t in mcp_tools.TOOL_DEFS}
    expected = {
        # Admin
        "get_company",
        "update_company",
        "get_consultant",
        "update_consultant",
        # Clients
        "list_clients",
        "get_client_detail",
        "create_client",
        "update_client",
        # Projects
        "list_projects",
        "create_project",
        "update_project",
        # Time
        "list_time_entries",
        "get_unbilled_time",
        "create_time_entry",
        "update_time_entry",
        "delete_time_entry",
        "write_off_time_entry",
        "undo_write_off_time_entry",
        # Expenses
        "list_expenses",
        "create_expense",
        "update_expense",
        "delete_expense",
        # Invoices
        "get_invoice_status_summary",
        "get_invoice_detail",
        "create_invoice",
        "submit_invoice",
        "mark_invoice_paid",
        "void_invoice",
        "render_invoice_pdf",
        # Analytics
        "get_dashboard_stats",
        "get_revenue_by_client",
        "get_effective_rate",
        "get_pnl_summary",
        # Payroll
        "record_payroll_run",
        "list_payroll_runs",
        # Reimbursements
        "get_unreimbursed_expenses",
        "record_reimbursement",
        # S-Corp
        "record_distribution",
        "list_distributions",
        "delete_distribution",
        "record_health_insurance_payment",
        "list_health_insurance_payments",
        "delete_health_insurance_payment",
        "record_estimated_tax_payment",
        "list_estimated_tax_payments",
        "delete_estimated_tax_payment",
        # Bank transactions
        "import_bank_transactions",
        "import_bank_transactions_csv",
        "list_bank_transactions",
        "categorize_bank_transaction",
        "batch_categorize_bank_transactions",
        "create_expense_from_bank_transaction",
        "get_unreconciled_bank_transactions",
        # Auto-Categorization
        "list_auto_categorize_rules",
        "suggest_categories",
        # Reconciliation
        "get_monthly_reconciliation",
    }
    assert names == expected, f"Missing: {expected - names}, Extra: {names - expected}"

    # Every tool has a handler
    for tool in mcp_tools.TOOL_DEFS:
        assert tool.name in mcp_tools._HANDLERS, f"No handler for {tool.name}"
