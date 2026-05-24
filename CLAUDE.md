# solobooks

@../claude-shared/CLAUDE.md

## Project context

Local-first billing + bookkeeping app for solo consultants (S-Corps,
LLCs, freelancers). Two-headed: FastAPI web UI for humans, MCP server
for Claude. Both over a single SQLite file. See `README.md` for the
full picture.

## Project-specific conventions

- **Service layer is the source of truth for logic.** HTTP routes and MCP
  tools are both thin adapters — they parse input, call a service
  function, format output. No business logic in routes or tools.
- **Models in `app/models.py`** for now. Split into `app/models/` when
  that file crosses ~500 lines.
- **Migrations are the source of truth for schema.** SQLModel classes
  must match; a schema test verifies correspondence. If the test fails,
  the SQL is right and the models are wrong.
- **CSV-on-write is planned but not yet implemented.** When it lands,
  every mutating service call will write a CSV snapshot to
  `exports/YYYY-MM-DD/<table>.csv`. Don't skip it on a "small" change.
- **PDF generation is deterministic given an invoice row.** The template
  reads the invoice + its lines and renders — no data shaping in the
  template.
- **MCP tools map 1:1 to service functions.** One tool = one verb =
  one service call. No tool calls another tool.

## Running / dev

- `make run` to start the web UI (port 8000, or 8001 in dev mode).
- `uv run python -m app.mcp_server` to run the MCP server on stdio.
- `make test` or `uv run pytest` for tests.
- `make lint` and `make format` before commits.
- `make backup` to snapshot local DB.
