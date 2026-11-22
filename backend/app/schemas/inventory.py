"""Pydantic v2 schemas for Inventory Ledger & Stock APIs."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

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

    model_config = ConfigDict(from_attributes=True)


class LiveStockListResponse(BaseModel):
    items: list[LiveStockResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class StockLedgerResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    qty_delta_base: Decimal
    unit_cost_base: Decimal
    txn_type: LedgerTxnType
    batch_code: str | None = None
    ref_type: str | None = None
    ref_id: uuid.UUID | None = None
    created_by: uuid.UUID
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
