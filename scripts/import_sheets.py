"""Import historical data from Excel timelog spreadsheets.

Usage:
    uv run python scripts/import_sheets.py                   # all files in data/
    uv run python scripts/import_sheets.py data/specific.xlsx # one file

Each workbook needs a matching config entry in CLIENT_CONFIGS below.
Copy an example and adjust columns/settings for your client's spreadsheet.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.services.imports import import_workbook  # noqa: E402

# ---------------------------------------------------------------------------
# Client configurations — add one entry per xlsx layout
#
# Keys:
#   client_name         — display name for the client
#   invoice_prefix      — short prefix for invoice numbers (e.g. 'ACME')
#   billing_type        — T_AND_M or FIXED_BID
#   default_terms       — payment terms (e.g. 'Net 30')
#   payment_method      — how they pay (e.g. 'ACH', 'Check')
#   hourly_rate         — default hourly rate
#   timelog_header_row  — 1-based row number of the header in the Timelog sheet
#   timelog_has_invoice_col — whether the timelog has an invoice column
#   has_checksum        — whether the Invoice Status sheet has a checksum column
#   has_billable_flag   — whether timelog has a billable column
#   timelog_columns     — column indices: date, hours, details, invoice, billable
# ---------------------------------------------------------------------------

CLIENT_CONFIGS: dict[str, dict] = {
    # Example:
    # "Acme Corp Worklog": {
    #     "client_name": "Acme Corp",
    #     "invoice_prefix": "AC",
    #     "billing_type": "T_AND_M",
    #     "default_terms": "Net 30",
    #     "payment_method": "ACH",
    #     "hourly_rate": 150,
    #     "timelog_header_row": 15,
    #     "timelog_has_invoice_col": True,
    #     "has_checksum": False,
    #     "timelog_columns": {
    #         "date": 0,
    #         "hours": 2,
    #         "details": 3,
    #         "invoice": 5,
    #     },
    # },
}


def _match_config(filename: str) -> dict | None:
    """Match a filename to its client config by prefix."""
    for key, config in CLIENT_CONFIGS.items():
        if filename.startswith(key):
            return config
    return None


def main(xlsx_paths: list[str]) -> None:
    if not xlsx_paths:
        # Default: import all xlsx files in data/
        data_dir = Path(settings.db_path).parent
        xlsx_paths = sorted(str(p) for p in data_dir.glob("*.xlsx"))
        if not xlsx_paths:
            print("No xlsx files found in data/")
            sys.exit(2)

    # Ensure DB exists (run migrations first)
    db_path = settings.db_path
    if not Path(db_path).exists():
        print(f"Database not found at {db_path}")
        print("Run: uv run python scripts/migrate.py")
        sys.exit(1)

    all_ok = True
    has_warnings = False
    for p in xlsx_paths:
        path = Path(p)
        if not path.exists():
            print(f"  MISSING  {p}")
            all_ok = False
            continue

        config = _match_config(path.name)
        if not config:
            print(f"  SKIP     {path.name}  (no matching client config)")
            continue

        print(f"  Importing {config['client_name']} from {path.name}...")
        result = import_workbook(db_path, str(path), config)

        print(f"    {result['invoices']} invoices, {result['time_entries']} time entries")

        if result["mismatches"]:
            has_warnings = True
            print(f"    WARNINGS ({len(result['mismatches'])} hour mismatches vs Invoice Status):")
            for m in result["mismatches"]:
                print(
                    f"      {m['invoice']}: {m['field']} "
                    f"expected={m['expected']} actual={m['actual']}"
                )
        else:
            print("    Validation: all billable hours match")

    if not all_ok:
        print("\nDone with errors — see above.")
        sys.exit(1)
    elif has_warnings:
        print("\nDone. Some hour totals differ from Invoice Status — likely")
        print("entries added after invoicing or manual adjustments.")
    else:
        print("\nDone. All imports validated.")


if __name__ == "__main__":
    main(sys.argv[1:])
