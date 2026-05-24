"""SQLModel classes for solobooks.

The SQL in migrations/ is the source of truth for schema. These classes
must match. A smoke test verifies the correspondence.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlmodel import Field, SQLModel


class Company(SQLModel, table=True):
    """Single-row table: the company that issues invoices."""

    __tablename__ = "company"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    display_name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Consultant(SQLModel, table=True):
    __tablename__ = "consultant"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    email: str
    address: Optional[str] = None
    phone: Optional[str] = None
    active: bool = True
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Client(SQLModel, table=True):
    __tablename__ = "client"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    bill_to_address: Optional[str] = None
    bill_to_emails: Optional[str] = None
    invoice_prefix: str
    default_terms: str = "Net 30"
    payment_method: Optional[str] = None
    payment_instructions: Optional[str] = None
    cadence: Optional[str] = None
    pdf_filename_prefix: Optional[str] = None
    active: bool = True
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Rate(SQLModel, table=True):
    __tablename__ = "rate"
    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: int = Field(foreign_key="client.id")
    consultant_id: int = Field(foreign_key="consultant.id")
    effective_from: date
    hourly_rate: Decimal
    created_at: datetime = Field(default_factory=datetime.now)


class Project(SQLModel, table=True):
    __tablename__ = "project"
    id: Optional[int] = Field(default=None, primary_key=True)
    client_id: int = Field(foreign_key="client.id")
    name: str
    billing_type: str  # T_AND_M | FIXED_BID
    quoted_amount: Optional[Decimal] = None
    active: bool = True
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Invoice(SQLModel, table=True):
    __tablename__ = "invoice"
    id: Optional[int] = Field(default=None, primary_key=True)
    invoice_number: str = Field(unique=True, index=True)
    client_id: int = Field(foreign_key="client.id")
    consultant_id: int = Field(foreign_key="consultant.id")
    billing_mode: str  # T_AND_M | FIXED_BID
    invoice_date: date
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    total: Decimal
    status: str = "DRAFT"
    notes_to_client: Optional[str] = None
    pdf_path: Optional[str] = None
    payment_received_date: Optional[date] = None
    payment_reference: Optional[str] = None
    deposit_date: Optional[date] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class TimeEntry(SQLModel, table=True):
    __tablename__ = "time_entry"
    id: Optional[int] = Field(default=None, primary_key=True)
    entry_date: date
    consultant_id: int = Field(foreign_key="consultant.id")
    client_id: int = Field(foreign_key="client.id")
    project_id: Optional[int] = Field(default=None, foreign_key="project.id")
    hours: Decimal
    details: Optional[str] = None
    billable: bool = True
    invoice_id: Optional[int] = Field(default=None, foreign_key="invoice.id")
    is_written_off: bool = False
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Expense(SQLModel, table=True):
    __tablename__ = "expense"
    id: Optional[int] = Field(default=None, primary_key=True)
    incurred_date: date
    consultant_id: int = Field(foreign_key="consultant.id")
    client_id: Optional[int] = Field(default=None, foreign_key="client.id")
    project_id: Optional[int] = Field(default=None, foreign_key="project.id")
    vendor: Optional[str] = None
    category: Optional[str] = None
    amount: Decimal
    billable: bool = False
    payment_source: str = "BUSINESS"  # BUSINESS | PERSONAL
    reimbursed_date: Optional[date] = None
    receipt_path: Optional[str] = None
    invoice_id: Optional[int] = Field(default=None, foreign_key="invoice.id")
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class PayrollRun(SQLModel, table=True):
    __tablename__ = "payroll_run"
    id: Optional[int] = Field(default=None, primary_key=True)
    pay_date: date
    period_start: date
    period_end: date
    gross_wages: Decimal
    employee_fica: Decimal
    employer_fica: Decimal
    federal_withholding: Decimal
    state_withholding: Decimal
    sehi_w2_amount: Optional[Decimal] = None
    retirement_employee_deferral: Optional[Decimal] = None
    net_pay: Decimal
    provider_run_id: Optional[str] = None
    tax_year: int
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class Distribution(SQLModel, table=True):
    __tablename__ = "distribution"
    id: Optional[int] = Field(default=None, primary_key=True)
    distribution_date: date
    amount: Decimal
    notes: Optional[str] = None
    tax_year: int
    bank_transaction_id: Optional[int] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class HealthInsurancePayment(SQLModel, table=True):
    __tablename__ = "health_insurance_payment"
    id: Optional[int] = Field(default=None, primary_key=True)
    coverage_month: str  # YYYY-MM
    premium_amount: Decimal
    business_to_personal_transfer_date: Optional[date] = None
    provider_pay_date: Optional[date] = None
    provider_confirmation_ref: Optional[str] = None
    tax_year: int
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class EstimatedTaxPayment(SQLModel, table=True):
    __tablename__ = "estimated_tax_payment"
    id: Optional[int] = Field(default=None, primary_key=True)
    jurisdiction: str  # FEDERAL | IL
    tax_year: int
    quarter: str  # Q1 | Q2 | Q3 | Q4
    due_date: date
    amount: Decimal
    paid_date: Optional[date] = None
    confirmation_ref: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class BankTransaction(SQLModel, table=True):
    __tablename__ = "bank_transaction"
    id: Optional[int] = Field(default=None, primary_key=True)
    posted_date: date
    amount: Decimal
    description: str
    bank_type: Optional[str] = None
    balance: Optional[Decimal] = None
    check_or_slip: Optional[str] = None
    suggested_category: Optional[str] = None
    confirmed_category: Optional[str] = None
    matched_entity_type: Optional[str] = None
    matched_entity_id: Optional[int] = None
    tax_year: int
    import_file: Optional[str] = None
    import_hash: Optional[str] = Field(default=None, unique=True)
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class InvoiceLine(SQLModel, table=True):
    __tablename__ = "invoice_line"
    id: Optional[int] = Field(default=None, primary_key=True)
    invoice_id: int = Field(foreign_key="invoice.id")
    line_type: str  # TIME | EXPENSE | FIXED_MILESTONE | MATERIAL | DISCOUNT | OTHER
    line_date: Optional[date] = None
    description: str
    quantity: Optional[Decimal] = None
    unit_rate: Optional[Decimal] = None
    amount: Decimal
    source_time_entry_id: Optional[int] = Field(default=None, foreign_key="time_entry.id")
    source_expense_id: Optional[int] = Field(default=None, foreign_key="expense.id")
    display_order: int = 0
    created_at: datetime = Field(default_factory=datetime.now)
