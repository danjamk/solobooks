-- Enable WAL journal mode for better concurrency.
-- Allows concurrent reads during writes (web UI + MCP server).
-- This is a no-op if already in WAL mode.
PRAGMA journal_mode=WAL;