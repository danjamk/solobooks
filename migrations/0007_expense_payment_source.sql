-- Add payment source and reimbursement tracking to expenses.
-- payment_source: 'BUSINESS' or 'PERSONAL'
-- reimbursed_date: set when a PERSONAL expense has been reimbursed

ALTER TABLE expense ADD COLUMN payment_source TEXT NOT NULL DEFAULT 'BUSINESS';
ALTER TABLE expense ADD COLUMN reimbursed_date TEXT;