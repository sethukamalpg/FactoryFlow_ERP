"""Pydantic v2 schemas for Inventory Ledger, Stock Equation Summary, Adjustments & Stock APIs."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.inventory import LedgerTxnType
from app.models.master import ItemType


class LiveStockResponse(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    item_type: ItemType
    qty_base: Decimal
    qty_display: Decimal
    base_unit: str
    display_unit: str
    conversion_factor: Decimal
    reorder_level: Decimal = Decimal("0.0000")
    is_low_stock: bool = False

    model_config = ConfigDict(from_attributes=True)


class LiveStockListResponse(BaseModel):
    items: list[LiveStockResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class StockSummaryItem(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    item_type: ItemType
    base_unit: str
    display_unit: str
    conversion_factor: Decimal
    opening_qty_base: Decimal
    receipts_qty_base: Decimal
    production_output_qty_base: Decimal
    returns_qty_base: Decimal
    issues_qty_base: Decimal
    dispatch_qty_base: Decimal
    adjustments_qty_base: Decimal
    closing_qty_base: Decimal
    opening_qty_display: Decimal
    closing_qty_display: Decimal
    reorder_level_base: Decimal
    reorder_level_display: Decimal
    is_low_stock: bool
    valuation: Decimal


class StockSummaryResponse(BaseModel):
    items: list[StockSummaryItem]
    total: int


class StockLedgerResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    item_sku: str | None = None
    item_name: str | None = None
    base_unit: str | None = None
    display_unit: str | None = None
    qty_delta_base: Decimal
    qty_delta_display: Decimal | None = None
    unit_cost_base: Decimal
    txn_type: LedgerTxnType
    batch_code: str | None = None
    ref_type: str | None = None
    ref_id: uuid.UUID | None = None
    created_by: uuid.UUID
    created_by_username: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class StockLedgerListResponse(BaseModel):
    items: list[StockLedgerResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class FifoCostLayerResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    initial_qty_base: Decimal
    remaining_qty_base: Decimal
    unit_cost_base: Decimal
    batch_code: str | None = None
    expiry_date: date | None = None
    ref_type: str | None = None
    ref_id: uuid.UUID | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OpeningStockRequest(BaseModel):
    item_id: uuid.UUID
    qty_display: Decimal | None = None
    qty_base: Decimal | None = None
    unit_cost_display: Decimal | None = None
    unit_cost_base: Decimal | None = None
    batch_code: str | None = None
    expiry_date: date | None = None
    notes: str | None = None
    client_uuid: str | None = Field(default=None, description="Client idempotency UUID")


class OpeningStockResponse(BaseModel):
    item_id: uuid.UUID
    qty_base: Decimal
    unit_cost_base: Decimal
    batch_code: str | None
    ledger_entry_id: uuid.UUID
    layer_id: uuid.UUID
    message: str = "Opening stock recorded successfully"


class StockAdjustmentCreate(BaseModel):
    item_id: uuid.UUID
    qty_delta_display: Decimal | None = Field(default=None, description="Signed adjustment in display unit (+in, -out)")
    qty_delta_base: Decimal | None = Field(default=None, description="Signed adjustment in base unit (+in, -out)")
    unit_cost_display: Decimal | None = Field(default=None, gt=Decimal("0.0000"), description="Cost per display unit for positive adjustment")
    reason: str = Field(..., min_length=3, max_length=255)
    client_uuid: str | None = None


class StockAdjustmentResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    item_sku: str
    item_name: str
    qty_delta_base: Decimal
    qty_delta_display: Decimal
    reason: str
    ledger_entry_id: uuid.UUID
    created_by: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
