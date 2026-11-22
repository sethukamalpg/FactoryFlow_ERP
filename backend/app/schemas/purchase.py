"""
Phase 7 Purchase Schemas — Pydantic v2, strict Decimal, zero float.

GST calculation logic (computed, not stored separately — Purchase.total_amount = grand total):
  - intra-state (supplier.state_code == OUR_STATE_CODE="TN"):
      taxable_value = qty * rate_per_display_unit
      cgst = taxable_value * gst_rate / 2 / 100
      sgst = taxable_value * gst_rate / 2 / 100
      igst = 0
  - inter-state (supplier.state_code != "TN"):
      taxable_value = qty * rate_per_display_unit
      igst = taxable_value * gst_rate / 100
      cgst = sgst = 0
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class PurchaseLineCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    item_id: uuid.UUID
    qty_display: Decimal = Field(gt=0, description="Quantity in item's display_unit (e.g. kg)")
    rate_per_display_unit: Decimal = Field(gt=0, description="Ex-tax rate per display_unit (e.g. ₹45/kg)")
    batch_code: str | None = Field(default=None, max_length=64)
    expiry_date: date | None = None

    @field_validator("qty_display", "rate_per_display_unit", mode="before")
    @classmethod
    def coerce_decimal(cls, v: object) -> Decimal:
        return Decimal(str(v))


class PurchaseCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    supplier_id: uuid.UUID
    purchase_date: date
    reference_no: str | None = Field(default=None, max_length=64,
                                      description="Supplier invoice / bill number")
    notes: str | None = Field(default=None, max_length=500)
    lines: list[PurchaseLineCreate] = Field(min_length=1)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class PurchaseLineGSTDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: uuid.UUID
    sku: str
    item_name: str
    qty_display: Decimal
    display_unit: str
    qty_base: Decimal
    rate_per_display_unit: Decimal
    unit_cost_base: Decimal          # ex-tax cost per base unit (6-decimal)
    taxable_value: Decimal           # qty_display * rate_per_display_unit
    cgst_amount: Decimal             # 0 for inter-state
    sgst_amount: Decimal             # 0 for inter-state
    igst_amount: Decimal             # 0 for intra-state
    gst_total: Decimal
    line_total: Decimal              # taxable + gst_total
    batch_code: str | None
    expiry_date: date | None


class PurchaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    supplier_state_code: str
    created_by: uuid.UUID
    purchase_date: date
    status: str
    reference_no: str | None
    notes: str | None
    total_taxable: Decimal
    total_cgst: Decimal
    total_sgst: Decimal
    total_igst: Decimal
    total_gst: Decimal
    grand_total: Decimal             # = total_amount stored in DB
    lines: list[PurchaseLineGSTDetail]
    created_at: datetime
    updated_at: datetime


class PurchaseListResponse(BaseModel):
    items: list[PurchaseResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Supplier purchase summary
# ---------------------------------------------------------------------------

class SupplierPurchaseSummary(BaseModel):
    supplier_id: uuid.UUID
    supplier_name: str
    supplier_state_code: str
    total_purchases: int
    total_grand_total: Decimal
    purchases: list[PurchaseResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
