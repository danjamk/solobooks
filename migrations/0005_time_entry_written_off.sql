-- Add is_written_off flag to time_entry.
-- Allows marking unbilled time as intentionally not billed
-- without deleting the record.
ALTER TABLE time_entry ADD COLUMN is_written_off INTEGER NOT NULL DEFAULT 0;