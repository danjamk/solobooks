# Migrations

Sequenced SQL files. Naming: `NNNN_description.sql`. Run via:

    uv run python scripts/migrate.py

## Rules

- Every statement idempotent: `CREATE TABLE IF NOT EXISTS`,
  `CREATE INDEX IF NOT EXISTS`.
- SQLite does **not** support `ADD COLUMN IF NOT EXISTS`. For a new
  column, use a Python-side check in the migration script, or use a
  `.py` migration file (the runner will support both if we need it).
  For MVP, add-column happens rarely enough that a manual check is fine.
- Never edit an applied migration. Add a new one (`0002_*.sql`, etc.).
- `schema_migration` tracks applied versions.
