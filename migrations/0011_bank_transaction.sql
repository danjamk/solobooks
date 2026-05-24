-- Bank transactions imported from Chase CSV.
-- Used for reconciliation against payroll, distributions, etc.

CREATE TABLE IF NOT EXISTS bank_transaction (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    posted_date         TEXT    NOT NULL,
    amount              TEXT    NOT NULL,  -- Signed: negative = debit
    description         TEXT    NOT NULL,
    bank_type           TEXT,              -- ACH_CREDIT, DEBIT_CARD, etc.
    balance             TEXT,
    check_or_slip       TEXT,
    suggested_category  TEXT,
    confirmed_category  TEXT,
    matched_entity_type TEXT,              -- payroll_run, distribution, expense, etc.
    matched_entity_id   INTEGER,
    tax_year            INTEGER NOT NULL,
    import_file         TEXT,              -- Source filename for dedup
    import_hash         TEXT,              -- Hash of row for dedup
    notes               TEXT,
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_bt_posted_date ON bank_transaction(posted_date);
CREATE INDEX IF NOT EXISTS idx_bt_tax_year ON bank_transaction(tax_year);
CREATE INDEX IF NOT EXISTS idx_bt_confirmed_category ON bank_transaction(confirmed_category);
CREATE UNIQUE INDEX IF NOT EXISTS idx_bt_import_hash ON bank_transaction(import_hash);