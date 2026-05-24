-- 0002_contact_and_payment_details.sql
-- Add consultant address/phone, client payment instructions.

-- SQLite ALTER TABLE only supports ADD COLUMN, which is idempotent-safe
-- if we catch the "duplicate column" error. The migrate.py script handles this.

ALTER TABLE consultant ADD COLUMN address TEXT;
ALTER TABLE consultant ADD COLUMN phone TEXT;

ALTER TABLE client ADD COLUMN payment_instructions TEXT;