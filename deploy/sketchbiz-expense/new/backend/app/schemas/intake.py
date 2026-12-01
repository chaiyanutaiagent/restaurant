from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.accounting import JournalLineCreate


class Classification(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    category: Literal['expense', 'material_purchase', 'equipment_purchase', 'supporting_document'] = 'expense'
    description: str = Field(min_length=1, max_length=1000)
    occurred_on: date
    supplier_name: str = Field(default='', max_length=255)
    document_number: str = Field(default='', max_length=100)
    subtotal: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    vat_amount: Decimal = Field(default=Decimal('0'), ge=0, max_digits=15, decimal_places=2)
    total_amount: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    payment_status: Literal['unpaid', 'partial', 'paid'] = 'unpaid'
    account_code: str = Field(default='', max_length=50)
    accounting_date: date | None = None
    vat_treatment: Literal['pending', 'not_registered', 'claimable', 'nonclaimable', 'not_applicable'] = 'pending'
    wht_treatment: Literal['pending', 'reviewed_applicable', 'not_applicable'] = 'pending'


class SubmissionCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    request_id: UUID
    branch_id: UUID | None = None
    brand_id: UUID | None = None
    text: str = Field(min_length=1, max_length=10000)
    classification: Classification


class IntakeJournalLine(JournalLineCreate):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    debit_amount: Decimal = Field(default=Decimal('0'), ge=0, max_digits=15, decimal_places=2)
    credit_amount: Decimal = Field(default=Decimal('0'), ge=0, max_digits=15, decimal_places=2)
    description: str | None = Field(default=None, max_length=1000)

    @model_validator(mode='after')
    def one_side(self):
        if (self.debit_amount > 0) == (self.credit_amount > 0):
            raise ValueError('Each journal line needs exactly one positive debit or credit')
        return self


class IntakePosting(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    lines: list[IntakeJournalLine] = Field(default_factory=list, max_length=50)
    existing_entry_number: str | None = Field(default=None, min_length=1, max_length=30)

    @model_validator(mode='after')
    def new_or_existing(self):
        if self.existing_entry_number:
            if self.lines:
                raise ValueError('Linking an existing journal must not create new lines')
        elif len(self.lines) < 2:
            raise ValueError('New posting needs at least two journal lines')
        return self


class SubmissionAction(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    action: Literal['save_draft', 'submit', 'admin_confirm', 'admin_return', 'reject', 'resubmit', 'cancel', 'accounting_return', 'accounting_confirm']
    expected_version: int = Field(ge=1)
    reason: str = Field(default='', max_length=1000)
    classification: Classification | None = None
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    duplicate_resolution: str = Field(default='', max_length=1000)
    posting: IntakePosting | None = None


class ExportItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    expected_version: int = Field(ge=1)


class ExportCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    items: list[ExportItem] = Field(min_length=1, max_length=500)
