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
    display_unit: str = ""
    conversion_factor: Decimal = Decimal("1.0000")
    standard_batch_qty: Decimal
    scaled_required_qty: Decimal
    scaled_required_qty_display: Decimal = Decimal("0.0000")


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


# ---------------------------------------------------------------------------
# Phase 8: Production Runs, Consumptions, Variances & Costing Schemas
# ---------------------------------------------------------------------------
from datetime import date


class ActualRawMaterialInput(BaseModel):
    item_id: uuid.UUID = Field(..., description="Raw material item ID")
    actual_qty_display: Decimal = Field(..., gt=Decimal("0.0000"), description="Actual quantity consumed in item's display unit (e.g. kg, L)")
    actual_qty_base: Decimal | None = Field(default=None, gt=Decimal("0.0000"), description="Optional explicit quantity in base unit (e.g. g, ml)")


class ProductionRunCreate(BaseModel):
    product_variant_id: uuid.UUID = Field(..., description="Target finished product variant")
    planned_packets: int = Field(..., gt=0, description="Target packets planned for this production run")
    actual_raw_materials: list[ActualRawMaterialInput] = Field(..., min_length=1, description="Actual raw materials consumed")
    good_output_packets: int = Field(..., ge=0, description="Good finished retail packets produced")
    damaged_pouches: int = Field(default=0, ge=0, description="Damaged pouches during packaging (PROD_WASTAGE)")
    cartons_used: int = Field(default=0, ge=0, description="Master cartons consumed (PROD_ISSUE)")
    scrap_qty_base: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0.0000"), description="Wastage / process scrap recorded in base unit")
    labour_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), description="Direct labour cost for batch")
    overhead_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), description="Power / gas & factory overhead allocated to batch")
    manufacturing_date: date | None = Field(default=None, description="Manufacturing date of the batch")
    run_date: date | None = Field(default=None, description="Alias for manufacturing_date")
    shelf_life_days: int | None = Field(default=None, gt=0, description="Optional shelf life override in days")
    notes: str | None = Field(default=None, max_length=500)
    pouch_item_id: uuid.UUID | None = Field(default=None, description="Optional override for pouch item")
    carton_item_id: uuid.UUID | None = Field(default=None, description="Optional override for carton item")


class ProductionRunStart(BaseModel):
    product_variant_id: uuid.UUID = Field(..., description="Target finished product variant")
    planned_packets: int = Field(..., gt=0, description="Target packets planned for this production run")
    actual_raw_materials: list[ActualRawMaterialInput] = Field(..., min_length=1, description="Actual raw materials issued to floor")
    manufacturing_date: date | None = Field(default=None, description="Manufacturing date of the batch")
    run_date: date | None = Field(default=None, description="Alias for manufacturing_date")
    shelf_life_days: int | None = Field(default=None, gt=0, description="Optional shelf life override in days")
    notes: str | None = Field(default=None, max_length=500)


class ProductionRunComplete(BaseModel):
    good_output_packets: int = Field(..., ge=0, description="Good finished retail packets produced")
    damaged_pouches: int = Field(default=0, ge=0, description="Damaged pouches during packaging (PROD_WASTAGE)")
    cartons_used: int = Field(default=0, ge=0, description="Master cartons consumed (PROD_ISSUE)")
    scrap_qty_base: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0.0000"), description="Wastage / process scrap in base unit")
    labour_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), description="Direct labour cost")
    overhead_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), description="Power / gas & factory overhead")
    notes: str | None = Field(default=None, max_length=500)
    pouch_item_id: uuid.UUID | None = None
    carton_item_id: uuid.UUID | None = None


class ProductionRunCostUpdate(BaseModel):
    labour_cost: Decimal | None = Field(default=None, ge=Decimal("0.00"), description="Updated direct labour cost")
    overhead_cost: Decimal | None = Field(default=None, ge=Decimal("0.00"), description="Updated overhead cost")


class ProductionConsumptionDetail(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    base_unit: str
    display_unit: str
    planned_qty_base: Decimal
    actual_qty_base: Decimal
    planned_qty_display: Decimal
    actual_qty_display: Decimal
    unit_cost_base: Decimal
    line_cost: Decimal

    model_config = ConfigDict(from_attributes=True)


class ProductionVarianceDetail(BaseModel):
    id: uuid.UUID | None = None
    variance_type: str
    item_id: uuid.UUID | None = None
    item_name: str | None = None
    planned_qty: Decimal
    actual_qty: Decimal
    variance_pct: Decimal
    is_flagged: bool

    model_config = ConfigDict(from_attributes=True)


class FifoCostBreakdown(BaseModel):
    raw_materials_cost: Decimal
    pouches_cost: Decimal
    cartons_cost: Decimal
    labour_cost: Decimal
    overhead_cost: Decimal
    total_cost: Decimal


class ProductionRunResponse(BaseModel):
    id: uuid.UUID
    product_variant_id: uuid.UUID
    variant_sku: str
    variant_name: str
    bom_id: uuid.UUID
    bom_name: str
    bom_version_id: uuid.UUID
    bom_version_number: int
    status: str
    planned_packets: int
    good_output_packets: int | None = None
    damaged_pouches: int | None = 0
    cartons_used: int | None = 0
    scrap_qty_base: Decimal = Decimal("0.0000")
    scaling_factor: Decimal | None = None
    batch_code: str | None = None
    manufacturing_date: date
    run_date: date
    expiry_date: date | None = None
    labour_cost: Decimal
    overhead_cost: Decimal
    total_batch_cost: Decimal
    unit_cost_base: Decimal
    cost_per_packet: Decimal
    selling_price: Decimal
    gross_margin_pct: Decimal
    is_flagged: bool
    notes: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    consumptions: list[ProductionConsumptionDetail] = Field(default_factory=list)
    variances: list[ProductionVarianceDetail] = Field(default_factory=list)
    cost_breakdown: FifoCostBreakdown | None = None

    model_config = ConfigDict(from_attributes=True)


class ProductionRunListResponse(BaseModel):
    items: list[ProductionRunResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class DemandPlanVariantItem(BaseModel):
    product_variant_id: uuid.UUID
    item_id: uuid.UUID
    sku: str
    name: str
    pack_weight_g: Decimal
    base_yield_weight_g: Decimal
    packets_per_batch: int
    open_order_qty: Decimal
    live_fg_stock: Decimal
    in_progress_qty: Decimal
    net_deficit_packets: int
    recommended_batches: int
    recommended_packets: int
    open_order_count: int


class ProductionDemandPlanResponse(BaseModel):
    items: list[DemandPlanVariantItem]
    total_open_orders: int
    variants_needing_production: int


