"""FastAPI app entry.

Run: uv run uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
import sqlite3
import traceback
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .routes.web import router as web_router

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent

app = FastAPI(title="solobooks")

templates = Jinja2Templates(directory=str(APP_DIR / "templates"))
templates.env.globals["app_env"] = settings.env
templates.env.filters["money"] = lambda v: f"{float(v):,.2f}"


def _shortdate(v: str) -> str:
    """'2026-04-20' → 'Mon 4/20'"""
    from datetime import datetime as _dt

    d = _dt.strptime(v, "%Y-%m-%d")
    return f"{d.strftime('%a')} {d.month}/{d.day}"


templates.env.filters["shortdate"] = _shortdate

static_dir = APP_DIR / "static"
static_dir.mkdir(exist_ok=True)
app.mount(
    "/static",
    StaticFiles(directory=str(static_dir), follow_symlink=True),
    name="static",
)


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _period_start(period: str) -> str:
    """Return ISO date string for the start of the given period."""
    today = date.today()
    if period == "mtd":
        return today.replace(day=1).isoformat()
    if period == "qtd":
        q_month = ((today.month - 1) // 3) * 3 + 1
        return today.replace(month=q_month, day=1).isoformat()
    # ytd
    return today.replace(month=1, day=1).isoformat()


def _weeks_in_period(period: str) -> float:
    """Return number of weeks elapsed in the period (min 1)."""
    today = date.today()
    start = date.fromisoformat(_period_start(period))
    days = (today - start).days + 1
    return max(days / 7.0, 1.0)


def _client_filter(prefixes: list[str], conn: sqlite3.Connection):
    """Return (SQL fragment, params) for client filtering."""
    if not prefixes:
        return "", []
    placeholders = ",".join("?" * len(prefixes))
    ids = [
        r[0]
        for r in conn.execute(
            f"SELECT id FROM client WHERE invoice_prefix IN ({placeholders})",
            prefixes,
        ).fetchall()
    ]
    if not ids:
        return "AND 1=0", []
    ph = ",".join("?" * len(ids))
    return f"AND client_id IN ({ph})", ids


app.include_router(web_router)

_ERROR_HEADLINES = {
    400: "Bad request",
    403: "Forbidden",
    404: "Page not found",
    405: "Method not allowed",
    422: "Invalid input",
    500: "Something went wrong",
}


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    headline = _ERROR_HEADLINES.get(exc.status_code, "Error")
    return templates.TemplateResponse(
        name="error.html",
        request=request,
        status_code=exc.status_code,
        context={
            "title": f"{exc.status_code} — {headline}",
            "status_code": exc.status_code,
            "headline": headline,
            "detail": str(exc.detail) if exc.detail and exc.detail != headline else None,
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error(
        "Unhandled exception on %s %s:\n%s",
        request.method,
        request.url,
        traceback.format_exc(),
    )
    detail = None
    if settings.is_dev:
        detail = f"{type(exc).__name__}: {exc}"
    return templates.TemplateResponse(
        name="error.html",
        request=request,
        status_code=500,
        context={
            "title": "500 — Something went wrong",
            "status_code": 500,
            "headline": "Something went wrong",
            "detail": detail,
        },
    )


@app.get("/health")
def health():
    return {"ok": True, "db_path": settings.db_path}


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    conn = _get_db()
    try:
        clients = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, invoice_prefix FROM client WHERE active = 1 ORDER BY name"
            ).fetchall()
        ]
    finally:
        conn.close()

    return templates.TemplateResponse(
        name="index.html",
        request=request,
        context={"title": "solobooks", "clients": clients},
    )


@app.get("/dashboard/stats", response_class=HTMLResponse)
def dashboard_stats(
    request: Request,
    period: str = Query("ytd"),
    clients: list[str] = Query(default=[]),
):
    """HTMX partial: filtered stat cards + invoices + uninvoiced."""
    conn = _get_db()
    try:
        cf, cp = _client_filter(clients, conn)
        ps = _period_start(period)
        weeks = _weeks_in_period(period)

        # --- Stat cards ---
        total_hours = conn.execute(
            f"SELECT ROUND(COALESCE(SUM(hours), 0), 2) FROM time_entry "
            f"WHERE entry_date >= ? AND is_written_off = 0 {cf}",
            [ps, *cp],
        ).fetchone()[0]

        total_revenue = conn.execute(
            f"SELECT COALESCE(SUM(total), 0) FROM invoice "
            f"WHERE invoice_date >= ? AND status != 'VOIDED' {cf}",
            [ps, *cp],
        ).fetchone()[0]

        avg_weekly = round(float(total_hours) / weeks, 1) if total_hours else 0

        # Expense totals for the period (not client-filtered —
        # expenses are business-wide, not per-client)
        total_expenses = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expense WHERE incurred_date >= ?",
            [ps],
        ).fetchone()[0]

        unreimbursed = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM expense "
            "WHERE incurred_date >= ? AND payment_source = 'PERSONAL' "
            "AND reimbursed_date IS NULL",
            [ps],
        ).fetchone()[0]

        stats = {
            "total_hours": total_hours,
            "total_revenue": f"{float(total_revenue):,.0f}",
            "avg_weekly_hours": avg_weekly,
            "total_expenses": f"{float(total_expenses):,.0f}",
            "unreimbursed": f"{float(unreimbursed):,.0f}",
        }

        # --- Recent invoices (always show all time, filtered by client) ---
        recent = conn.execute(
            "SELECT i.invoice_number, c.name AS client_name, "
            "  i.invoice_date, i.total, i.status, "
            "  (SELECT ROUND(COALESCE(SUM(te.hours), 0), 2) "
            "   FROM time_entry te WHERE te.invoice_id = i.id"
            "  ) AS hours "
            f"FROM invoice i JOIN client c ON i.client_id = c.id "
            f"WHERE i.status != 'VOIDED' {cf.replace('client_id', 'i.client_id')} "
            "ORDER BY i.invoice_date DESC LIMIT 10",
            cp,
        ).fetchall()
        recent_invoices = [dict(r) for r in recent]

        # --- Uninvoiced hours/dollars per client ---
        uninvoiced = conn.execute(
            "SELECT c.name AS client_name, "
            "  ROUND(COALESCE(SUM(te.hours), 0), 2) AS hours, "
            "  ROUND(COALESCE(SUM(te.hours * r.hourly_rate), 0), 0) "
            "    AS amount, "
            "  MIN(te.entry_date) AS first_date, "
            "  MAX(te.entry_date) AS last_date, "
            "  c.cadence "
            "FROM time_entry te "
            "JOIN client c ON te.client_id = c.id "
            "JOIN rate r ON r.client_id = te.client_id "
            "WHERE te.invoice_id IS NULL AND te.billable = 1 "
            "AND te.is_written_off = 0 "
            f"  {cf.replace('client_id', 'te.client_id')} "
            "GROUP BY c.id HAVING SUM(te.hours) > 0 "
            "ORDER BY amount DESC",
            cp,
        ).fetchall()
        uninvoiced_items = [dict(r) for r in uninvoiced]
    finally:
        conn.close()

    return templates.TemplateResponse(
        name="_dashboard_stats.html",
        request=request,
        context={
            "stats": stats,
            "recent_invoices": recent_invoices,
            "uninvoiced": uninvoiced_items,
        },
    )


@app.get("/dashboard/chart-data")
def dashboard_chart_data():
    """Return 12 months of monthly revenue by client + weekly hours."""
    conn = _get_db()
    try:
        today = date.today()
        twelve_months_ago = (today.replace(day=1) - timedelta(days=365)).replace(day=1)
        start = twelve_months_ago.isoformat()

        # Monthly revenue by client (stacked bars) — based on date worked
        rev_rows = conn.execute(
            "SELECT strftime('%Y-%m', te.entry_date) AS month, "
            "  c.name AS client_name, "
            "  ROUND(SUM(te.hours * r.hourly_rate), 2) AS revenue "
            "FROM time_entry te "
            "JOIN client c ON te.client_id = c.id "
            "JOIN rate r ON r.client_id = te.client_id "
            "WHERE te.entry_date >= ? AND te.billable = 1 "
            "AND te.is_written_off = 0 "
            "GROUP BY month, c.name "
            "ORDER BY month",
            (start,),
        ).fetchall()

        # Build month labels and per-client series
        clients_seen: dict[str, dict[str, float]] = {}
        months_set: set[str] = set()
        for r in rev_rows:
            m, cn, rev = r["month"], r["client_name"], float(r["revenue"])
            months_set.add(m)
            clients_seen.setdefault(cn, {})[m] = rev

        # Fill in all months in range
        months: list[str] = []
        cursor = twelve_months_ago
        while cursor <= today.replace(day=1):
            months.append(cursor.strftime("%Y-%m"))
            if cursor.month == 12:
                cursor = cursor.replace(year=cursor.year + 1, month=1)
            else:
                cursor = cursor.replace(month=cursor.month + 1)

        revenue_datasets = []
        for client_name, month_data in clients_seen.items():
            revenue_datasets.append(
                {
                    "label": client_name,
                    "data": [month_data.get(m, 0) for m in months],
                }
            )

        # Weekly hours (line) — ISO week buckets
        hours_rows = conn.execute(
            "SELECT strftime('%Y-W%W', entry_date) AS week, "
            "  MIN(entry_date) AS week_start, "
            "  MAX(entry_date) AS week_end, "
            "  ROUND(SUM(hours), 2) AS hours "
            "FROM time_entry "
            "WHERE entry_date >= ? "
            "GROUP BY week "
            "ORDER BY week",
            (start,),
        ).fetchall()

        weekly_hours = [
            {
                "x": r["week_start"],
                "y": float(r["hours"]),
                "start": r["week_start"],
                "end": r["week_end"],
            }
            for r in hours_rows
        ]

    finally:
        conn.close()

    return JSONResponse(
        {
            "months": months,
            "revenue": revenue_datasets,
            "weeklyHours": weekly_hours,
        }
    )
