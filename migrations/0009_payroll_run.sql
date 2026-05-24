-- Track payroll runs for reconciliation and year-end reporting.
-- One record per payroll run. No hard deletes.

CREATE TABLE IF NOT EXISTS payroll_run (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    pay_date                    TEXT    NOT NULL,
    period_start                TEXT    NOT NULL,
    period_end                  TEXT    NOT NULL,
    gross_wages                 TEXT    NOT NULL,  -- Decimal as text
    employee_fica               TEXT    NOT NULL,
    employer_fica               TEXT    NOT NULL,
    federal_withholding         TEXT    NOT NULL,
    state_withholding           TEXT    NOT NULL,
    sehi_w2_amount              TEXT,              -- SEHI included in Box 1
    retirement_employee_deferral TEXT,             -- Solo 401k only; null for SEP-IRA
    net_pay                     TEXT    NOT NULL,
    provider_run_id             TEXT,              -- External reference (payroll provider)
    tax_year                    INTEGER NOT NULL,
    notes                       TEXT,
    created_at                  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at                  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_payroll_run_tax_year ON payroll_run(tax_year);
CREATE INDEX IF NOT EXISTS idx_payroll_run_pay_date ON payroll_run(pay_date);