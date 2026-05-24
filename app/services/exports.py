"""CSV snapshots on write + on-demand XLSX export.

Stub. Writes each table to exports/YYYY-MM-DD/<table>.csv after every
mutating service call (backup-on-write invariant). One-shot XLSX export
lands a multi-sheet workbook matching the legacy spreadsheet format.
"""
