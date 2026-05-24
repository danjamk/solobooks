-- S-Corp financial flow entities: distributions, health insurance, estimated taxes.
-- No hard deletes on these records.

CREATE TABLE IF NOT EXISTS distribution (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    distribution_date    TEXT    NOT NULL,
    amount               TEXT    NOT NULL,  -- Decimal as text
    notes                TEXT,
    tax_year             INTEGER NOT NULL,
    bank_transaction_id  INTEGER,           -- FK added when bank_transaction table lands
    created_at           TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_distribution_tax_year ON distribution(tax_year);
CREATE INDEX IF NOT EXISTS idx_distribution_date ON distribution(distribution_date);

CREATE TABLE IF NOT EXISTS health_insurance_payment (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    coverage_month                  TEXT    NOT NULL,  -- YYYY-MM
    premium_amount                  TEXT    NOT NULL,
    business_to_personal_transfer_date TEXT,
    provider_pay_date               TEXT,
    provider_confirmation_ref       TEXT,
    tax_year                        INTEGER NOT NULL,
    notes                           TEXT,
    created_at                      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at                      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_hip_tax_year ON health_insurance_payment(tax_year);
CREATE UNIQUE INDEX IF NOT EXISTS idx_hip_coverage_month
    ON health_insurance_payment(coverage_month);

CREATE TABLE IF NOT EXISTS estimated_tax_payment (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    jurisdiction      TEXT    NOT NULL,  -- FEDERAL | IL
    tax_year          INTEGER NOT NULL,
    quarter           TEXT    NOT NULL,  -- Q1 | Q2 | Q3 | Q4
    due_date          TEXT    NOT NULL,
    amount            TEXT    NOT NULL,
    paid_date         TEXT,
    confirmation_ref  TEXT,
    notes             TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_etp_tax_year ON estimated_tax_payment(tax_year);
CREATE INDEX IF NOT EXISTS idx_etp_jurisdiction ON estimated_tax_payment(jurisdiction);