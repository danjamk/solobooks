-- 0003_company_info.sql
-- Company entity for invoice header (single-row table).

CREATE TABLE IF NOT EXISTS company (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL,
    display_name    TEXT,
    address         TEXT,
    phone           TEXT,
    email           TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);