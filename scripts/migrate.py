"""Apply pending SQL migrations in order. Idempotent — safe to re-run."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

# Allow running as `python scripts/migrate.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402


def main() -> None:
    db_path = Path(settings.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")

    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migration ("
        "version TEXT PRIMARY KEY, "
        "applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    conn.commit()

    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migration")}

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    files = sorted(migrations_dir.glob("*.sql"))

    pending = [f for f in files if f.stem not in applied]
    if not pending:
        print(f"up to date ({len(files)} applied, 0 pending)")
        conn.close()
        return

    for f in files:
        version = f.stem
        if version in applied:
            print(f"  skip  {version}")
            continue
        print(f"  apply {version}")
        sql = f.read_text()
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migration(version) VALUES (?)", (version,))
        conn.commit()

    conn.close()
    print(f"done ({len(pending)} applied).")


if __name__ == "__main__":
    main()
