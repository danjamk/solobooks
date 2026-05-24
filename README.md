# solobooks

Local-first billing and bookkeeping for solo consultants. Track time,
generate invoices, manage expenses, reconcile bank transactions, and
handle S-Corp financials (payroll, distributions, health insurance,
estimated taxes) — all from a single SQLite database.

Two interfaces to the same data:

- **Web UI** (FastAPI + HTMX + Jinja + Alpine) for time entry, invoice
  generation, financial dashboards, and reconciliation.
- **MCP server** (49 tools) exposing the same data to Claude Code /
  Claude Desktop for CRUD, analytics, and ad-hoc queries.

## Features

- Time tracking with per-client rates and billing periods
- Invoice generation with PDF rendering (WeasyPrint)
- Expense tracking with reimbursement workflow
- Bank transaction import (Chase CSV) with auto-categorization
- Monthly reconciliation reports
- S-Corp financials: payroll runs, shareholder distributions,
  health insurance payments, estimated tax payments
- Revenue analytics, P&L summaries, effective rate calculations
- Dark mode, client filtering, period selection
- Full MCP server for AI-assisted bookkeeping

## Quickstart

```bash
# Clone and install
git clone https://github.com/youruser/solobooks.git
cd solobooks
uv sync

# Configure
cp .env.example .env          # defaults to dev mode on port 8001

# Option A: Interactive setup (walks you through company/consultant/client)
make provision

# Option B: Sample data (no prompts — good for trying it out)
make provision-sample

# Option C: Just migrations (configure via the web UI Settings page)
make migrate

# Start the web UI
make run                       # http://localhost:8001
```

The interactive setup (`make provision`) will prompt for your company name,
consultant info, and first client. You can also skip it and configure
everything via **Settings** in the web UI.

## Configuration

All configuration is via environment variables (or `.env` file).
See `.env.example` for the full list:

| Variable | Default | Description |
|----------|---------|-------------|
| `SB_ENV` | `prod` | Environment (`dev` or `prod`) |
| `SB_DB_PATH` | `./data/billing.db` | SQLite database path |
| `SB_EXPORTS_DIR` | `./exports` | CSV export directory |
| `SB_PDFS_DIR` | `./pdfs` | Generated PDF directory |
| `SB_WEB_PORT` | `8000` (prod) / `8001` (dev) | Web UI port |
| `SB_BACKUP_DIR` | `./backups` | Backup directory |

## MCP Server

The MCP server exposes 49 tools across 12 categories. Register it with
Claude Code or Claude Desktop:

### Claude Code

```bash
claude mcp add solobooks -s project -- \
  uv run --directory /path/to/solobooks \
  python -m app.mcp_server
```

### Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "solobooks": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/solobooks",
               "python", "-m", "app.mcp_server"]
    }
  }
}
```

### Tool Categories

| Category | Tools |
|----------|-------|
| Admin | get/update company, get/update consultant |
| Clients | list, detail, create, update |
| Projects | list, create, update |
| Time | list, unbilled, create, update, delete, write off, undo write-off |
| Expenses | list, create, update, delete |
| Reimbursements | get unreimbursed, record reimbursement (batch) |
| Invoices | summary, detail, create, submit, mark paid, void, render PDF |
| Analytics | dashboard stats, revenue by client, effective rate, P&L |
| Payroll | record payroll run, list payroll runs |
| S-Corp | record/list distributions, health insurance payments, estimated tax payments |
| Banking | import bank transactions (Chase CSV), list, categorize, create expense from transaction, get unreconciled |
| Reconciliation | monthly reconciliation report |

## Project Layout

```
app/              - FastAPI app, MCP server, services, models, templates
app/services/     - Business logic (invoicing, time, clients, expenses,
                    projects, analytics, admin, payroll, scorp, banking,
                    reconciliation)
app/static/       - CSS
app/templates/    - Jinja2 templates
migrations/       - Sequenced .sql files, idempotent, run by scripts/migrate.py
scripts/          - migrate.py, import_sheets.py
tests/            - pytest (unit, integration, smoke)
data/             - billing.db (gitignored)
backups/          - Timestamped DB backups (gitignored)
pdfs/             - Generated invoice PDFs (gitignored)
```

## Development

```bash
make run           # Start web UI with hot reload
make test          # Run test suite
make lint          # Run ruff linter
make format        # Auto-format with ruff
make migrate       # Apply database migrations
make backup        # Timestamped DB backup
make health        # Check service, web UI, and DB health
```

## Migrations

- Each migration is a `NNNN_description.sql` file under `migrations/`.
- Every statement must be idempotent: `CREATE TABLE IF NOT EXISTS`,
  `CREATE INDEX IF NOT EXISTS`.
- Never edit an applied migration. Add a new one.
- `schema_migration` table tracks which versions have been applied.

## Persistent Service (macOS)

For production use, install as a launchd service:

```bash
make service-install     # Install and start
make service-status      # Check status
make service-uninstall   # Stop and remove
make deploy              # Full deploy: stop, backup, migrate, restart
```

## Contributing

1. Fork the repo
2. Create a feature branch
3. Make your changes
4. Run `make test && make lint`
5. Submit a PR

## License

MIT
