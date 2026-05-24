-- 0001_initial.sql
-- Initial schema for solobooks.
-- All statements are idempotent; safe to re-run.

CREATE TABLE IF NOT EXISTS schema_migration (
    version    TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS consultant (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    email       TEXT    NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS client (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL,
    bill_to_address TEXT,
    bill_to_emails  TEXT,
    invoice_prefix  TEXT    NOT NULL,
    default_terms   TEXT    NOT NULL DEFAULT 'Net 30',
    payment_method  TEXT,
    cadence         TEXT,
    active          INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS rate (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id      INTEGER NOT NULL REFERENCES client(id),
    consultant_id  INTEGER NOT NULL REFERENCES consultant(id),
    effective_from TEXT    NOT NULL,
    hourly_rate    NUMERIC NOT NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rate_lookup ON rate(client_id, consultant_id, effective_from);

CREATE TABLE IF NOT EXISTS project (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id      INTEGER NOT NULL REFERENCES client(id),
    name           TEXT    NOT NULL,
    billing_type   TEXT    NOT NULL CHECK (billing_type IN ('T_AND_M','FIXED_BID')),
    quoted_amount  NUMERIC,
    active         INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_project_client ON project(client_id);

CREATE TABLE IF NOT EXISTS invoice (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number        TEXT    NOT NULL UNIQUE,
    client_id             INTEGER NOT NULL REFERENCES client(id),
    consultant_id         INTEGER NOT NULL REFERENCES consultant(id),
    billing_mode          TEXT    NOT NULL CHECK (billing_mode IN ('T_AND_M','FIXED_BID')),
    invoice_date          TEXT    NOT NULL,
    period_start          TEXT,
    period_end            TEXT,
    total                 NUMERIC NOT NULL,
    status                TEXT    NOT NULL DEFAULT 'DRAFT'
                                   CHECK (status IN ('DRAFT','SUBMITTED','PAID','VOIDED','OVERDUE')),
    notes_to_client       TEXT,
    pdf_path              TEXT,
    payment_received_date TEXT,
    payment_reference     TEXT,
    deposit_date          TEXT,
    created_at            TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at            TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_invoice_client ON invoice(client_id, invoice_date);
CREATE INDEX IF NOT EXISTS idx_invoice_status ON invoice(status);

CREATE TABLE IF NOT EXISTS time_entry (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date     TEXT    NOT NULL,
    consultant_id  INTEGER NOT NULL REFERENCES consultant(id),
    client_id      INTEGER NOT NULL REFERENCES client(id),
    project_id     INTEGER REFERENCES project(id),
    hours          NUMERIC NOT NULL,
    details        TEXT,
    billable       INTEGER NOT NULL DEFAULT 1,
    invoice_id     INTEGER REFERENCES invoice(id),
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_time_entry_client_date ON time_entry(client_id, entry_date);
CREATE INDEX IF NOT EXISTS idx_time_entry_invoice ON time_entry(invoice_id);

CREATE TABLE IF NOT EXISTS expense (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    incurred_date  TEXT    NOT NULL,
    consultant_id  INTEGER NOT NULL REFERENCES consultant(id),
    client_id      INTEGER REFERENCES client(id),
    project_id     INTEGER REFERENCES project(id),
    vendor         TEXT,
    category       TEXT,
    amount         NUMERIC NOT NULL,
    billable       INTEGER NOT NULL DEFAULT 0,
    receipt_path   TEXT,
    invoice_id     INTEGER REFERENCES invoice(id),
    notes          TEXT,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_expense_client_date ON expense(client_id, incurred_date);
CREATE INDEX IF NOT EXISTS idx_expense_invoice ON expense(invoice_id);

CREATE TABLE IF NOT EXISTS invoice_line (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id            INTEGER NOT NULL REFERENCES invoice(id),
    line_type             TEXT    NOT NULL
                                   CHECK (line_type IN ('TIME','EXPENSE','FIXED_MILESTONE','MATERIAL','DISCOUNT','OTHER')),
    line_date             TEXT,
    description           TEXT    NOT NULL,
    quantity              NUMERIC,
    unit_rate             NUMERIC,
    amount                NUMERIC NOT NULL,
    source_time_entry_id  INTEGER REFERENCES time_entry(id),
    source_expense_id     INTEGER REFERENCES expense(id),
    display_order         INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_invoice_line_invoice ON invoice_line(invoice_id, display_order);
