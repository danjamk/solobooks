# Manual Test Plan

This walks through every major feature in solobooks using seeded test
data. Takes about 10 minutes.

## Setup

```bash
make provision-sample     # skip if you already have data
make seed-test-data       # adds "Widgets Inc" test client + data
make run                  # http://localhost:8000
```

## 1. Dashboard

Open http://localhost:8000

- [ ] Page loads without errors
- [ ] Stat cards show Hours, Revenue, Avg Weekly, Expenses, Unreimbursed
- [ ] Period toggle (YTD / QTD / MTD) updates the stats
- [ ] Client filter dropdown shows "Widgets Inc" — select/deselect updates stats
- [ ] Revenue chart renders with bars and weekly hours line
- [ ] Recent invoices table shows the WI invoice
- [ ] Uninvoiced section shows unbilled hours for Widgets Inc
- [ ] Dark mode toggle works (moon/sun button in header)

## 2. Time Tracking

Navigate to **Time**

- [ ] Unbilled summary card shows hours, amount, date range
- [ ] Time entries table shows entries (sorted newest first)
- [ ] Filter by date range — entries update
- [ ] Filter by client — entries update
- [ ] "Show invoiced" toggle reveals invoiced entries
- [ ] Add a new time entry:
  - Set today's date, select Widgets Inc, enter 2.5 hours, add a description
  - Submit — entry appears at top of list
- [ ] Click an entry row to edit inline
- [ ] Delete an uninvoiced entry (trash icon)
- [ ] Write off an entry — it disappears from the unbilled view
- [ ] Show "Written off" filter — written-off entry appears
- [ ] Undo write-off — entry returns to unbilled
- [ ] Export CSV — downloads a .csv file

## 3. Expenses

Navigate to **Expenses**

- [ ] Summary cards show total, business, personal, unreimbursed
- [ ] Expenses table shows the seeded expenses
- [ ] Filter by payment source (Business / Personal)
- [ ] Filter by category
- [ ] Add a new expense:
  - Date, amount, vendor, category, select "Personal" payment source
  - Submit — appears in list
- [ ] Click an expense row to edit inline
- [ ] Mark a personal expense as reimbursed (checkmark button)
- [ ] Delete an expense
- [ ] Export CSV — downloads a .csv file

## 4. Invoices

Navigate to **Invoices**

- [ ] Invoice list shows the WI invoice (status: SUBMITTED)
- [ ] Click the invoice number — detail page loads
- [ ] Detail page shows line items, totals, client info
- [ ] Download PDF — PDF renders and downloads
- [ ] Open the PDF — verify it has company name, line items, totals
- [ ] Mark as Paid:
  - Enter a payment date and optional reference
  - Submit — status changes to PAID
- [ ] Create a new invoice:
  - Go to Clients > Widgets Inc
  - Note the unbilled hours section
  - Go to Invoices, click "New Invoice"
  - Select Widgets Inc, set period dates covering the unbilled entries
  - Preview shows the entries and total
  - Submit — invoice is created, entries are now linked
- [ ] Void an invoice — status changes to VOIDED, entries are unlinked

## 5. Clients

Navigate to **Clients**

- [ ] Client list shows Widgets Inc (and Sample Client if provisioned)
- [ ] Click Widgets Inc — detail page loads
- [ ] Detail shows: metrics (invoices, total billed, outstanding), rate, invoices, unbilled
- [ ] Edit client info — change a field, save, verify it persisted
- [ ] Change hourly rate — verify rate history shows both rates
- [ ] Create a new client:
  - Go to Clients, click "New Client"
  - Fill in name, invoice prefix, hourly rate
  - Submit — client appears in list
- [ ] "Write Off All" unbilled time — clears the unbilled section

## 6. Settings

Navigate to **Settings**

- [ ] Company and Consultant cards show current info
- [ ] Click Company — detail page loads
- [ ] Edit company info — change name, save, verify
- [ ] Click Consultant — detail page loads
- [ ] Edit consultant info — change phone, save, verify

## 7. Finances

Navigate to **Finances**

### Dashboard tab
- [ ] Hero cards show revenue, expenses, net income, distributions
- [ ] Period selector (YTD/QTD/MTD/Custom) updates values

### Income tab
- [ ] Revenue by client table shows Widgets Inc
- [ ] Invoice status summary shows counts

### Transactions tab
- [ ] Bank transactions list shows the seeded transactions
- [ ] Some have suggested categories (payroll, software, etc.)
- [ ] Export CSV works

### Tax tab
- [ ] Payroll runs table shows the seeded run
- [ ] Health insurance section shows the seeded payment
- [ ] Hero cards show totals

### Reconciliation tab
- [ ] Select current month
- [ ] Cash flow summary shows credits/debits
- [ ] Uncategorized transactions are listed
- [ ] Payroll section shows the run

## 8. Reconciliation (Standalone)

Navigate to **Finances > Reconciliation** tab (or `/reconciliation`)

- [ ] Month selector works
- [ ] All sections render: cash flow, bank transactions, payroll, distributions, health insurance

## 9. Dark Mode

- [ ] Toggle dark mode from any page
- [ ] All pages render correctly in dark mode
- [ ] Toggle persists across page navigation
- [ ] Charts adapt to dark mode colors

## Cleanup

```bash
# Stop the server (Ctrl+C), then:
make clean-test-data      # removes Widgets Inc and all test data
```

## Automated Tests

```bash
make test                 # 148 unit tests
make lint                 # ruff linter
```

## Quick Smoke Test (No UI)

If you just want to verify the app starts:

```bash
make provision-sample
curl -s http://localhost:8000/health | python -m json.tool
# Should show: {"ok": true, "db_path": "..."}
```
