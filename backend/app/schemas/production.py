"""Pydantic v2 schemas for BOMs, Versions, Packaging BOM lines, and Scaled BOM."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.master import ItemResponse


# ---------------------------------------------------------------------------
# BOM Lines
# ---------------------------------------------------------------------------
class BomLineCreate(BaseModel):
    item_id: uuid.UUID
    qty_per_batch: Decimal = Field(..., gt=Decimal("0.0000"), description="Quantity in item's base unit per base yield batch")
    notes: str | None = None


class BomLineResponse(BaseModel):
    id: uuid.UUID
    bom_version_id: uuid.UUID
    item_id: uuid.UUID
    qty_per_batch: Decimal
    notes: str | None = None
    item: ItemResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Packaging BOM Lines
# ---------------------------------------------------------------------------
class PackagingBomLineCreate(BaseModel):
    item_id: uuid.UUID
    qty_per_packet: Decimal = Field(..., gt=Decimal("0.0000"), description="Packaging units consumed per retail packet")
    product_variant_id: uuid.UUID | None = None


class PackagingBomLineResponse(BaseModel):
    id: uuid.UUID
    bom_version_id: uuid.UUID
    product_variant_id: uuid.UUID | None = None
    item_id: uuid.UUID
    qty_per_packet: Decimal
    item: ItemResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# BOM Version
# ---------------------------------------------------------------------------
class BomVersionCreate(BaseModel):
    base_yield_weight_g: Decimal = Field(default=Decimal("40000.0000"), gt=Decimal("0.0000"), description="Total dough yield weight in grams")
    variance_threshold_pct: Decimal = Field(default=Decimal("3.0000"), ge=Decimal("0.0000"), description="Allowed variance tolerance %")
    is_active: bool = True
    lines: list[BomLineCreate] = Field(default_factory=list)


class BomVersionResponse(BaseModel):
    id: uuid.UUID
    bom_id: uuid.UUID
    version_number: int
    base_yield_weight_g: Decimal
    variance_threshold_pct: Decimal
    is_active: bool
    created_at: datetime
    bom_lines: list[BomLineResponse] = Field(default_factory=list)
    packaging_bom_lines: list[PackagingBomLineResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# BOM Header
# ---------------------------------------------------------------------------
class BomCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True
    initial_version: BomVersionCreate | None = None


class BomUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class BomResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    is_active: bool
    created_at: datetime
    active_version: BomVersionResponse | None = None
    versions: list[BomVersionResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class BomListResponse(BaseModel):
    items: list[BomResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Scaled BOM Calculation Schema
# ---------------------------------------------------------------------------
class ScaledIngredientLine(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    base_unit: str
    standard_batch_qty: Decimal
    scaled_required_qty: Decimal


class ScaledPackagingLine(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    base_unit: str
    qty_per_packet: Decimal
    scaled_required_qty: Decimal


class ScaledBomResponse(BaseModel):
    product_variant_id: uuid.UUID
    variant_sku: str
    variant_name: str
    pack_weight_g: Decimal
    planned_packets: int
    packets_per_carton: Decimal
    cartons_required: int
    bom_id: uuid.UUID
    bom_name: str
    bom_version_id: uuid.UUID
    version_number: int
    base_yield_weight_g: Decimal
    scaling_factor: Decimal  # M = (planned_packets * pack_weight_g) / base_yield_weight_g
    ingredients: list[ScaledIngredientLine]
    packaging: list[ScaledPackagingLine]
