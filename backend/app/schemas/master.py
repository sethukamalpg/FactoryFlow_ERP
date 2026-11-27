"""Pydantic v2 schemas for Master Data: Items, ProductVariants, Customers, Suppliers."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.master import CustomerType, ItemType


# ---------------------------------------------------------------------------
# UOM Compatibility Validator
# ---------------------------------------------------------------------------
VALID_UOM_PAIRS = {
    ("kg", "g"): Decimal("1000.0000"),
    ("l", "ml"): Decimal("1000.0000"),
    ("pcs", "pcs"): Decimal("1.0000"),
    ("pkt", "pkt"): Decimal("1.0000"),
    ("carton", "carton"): Decimal("1.0000"),
    ("box", "box"): Decimal("1.0000"),
    ("g", "g"): Decimal("1.0000"),
    ("ml", "ml"): Decimal("1.0000"),
    ("m", "m"): Decimal("1.0000"),
    ("roll", "roll"): Decimal("1.0000"),
}


def validate_uom_compatibility(display_unit: str, base_unit: str, factor: Decimal) -> Decimal:
    """Validate that display_unit and base_unit are dimensionally compatible."""
    d = display_unit.strip().lower()
    b = base_unit.strip().lower()

    if (d, b) in VALID_UOM_PAIRS:
        expected = VALID_UOM_PAIRS[(d, b)]
        if factor != expected:
            raise ValueError(
                f"Incompatible conversion factor for {display_unit}->{base_unit}. "
                f"Expected {expected}, got {factor}"
            )
        return expected

    if d == b:
        if factor != Decimal("1.0000"):
            raise ValueError(f"Identical units ({display_unit}->{base_unit}) must have conversion_factor = 1.0000")
        return Decimal("1.0000")

    # If display is carton / master carton: conversion_factor must remain 1.0000
    if "carton" in d or "box" in d:
        if factor != Decimal("1.0000"):
            raise ValueError("Master Carton conversion_factor must be 1.0000")
        return Decimal("1.0000")

    return factor


# ---------------------------------------------------------------------------
# Items Schemas
# ---------------------------------------------------------------------------
class ItemCreate(BaseModel):
    sku: str = Field(..., max_length=64, description="Unique SKU code")
    name: str = Field(..., max_length=255)
    item_type: ItemType
    base_unit: str = Field(..., max_length=16, description="Unit in stock ledger (g, ml, pcs, pkt)")
    display_unit: str = Field(..., max_length=16, description="Unit for display (kg, L, carton, pkt)")
    conversion_factor: Decimal = Field(default=Decimal("1.0000"), ge=Decimal("0.0001"))
    gst_rate: Decimal = Field(default=Decimal("5.0000"), ge=Decimal("0.0000"))
    reorder_level: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0.0000"))
    hsn_code: str | None = Field(default=None, max_length=8)
    is_active: bool = True

    @field_validator("conversion_factor")
    @classmethod
    def check_uom(cls, v: Decimal, info) -> Decimal:
        data = info.data
        if "display_unit" in data and "base_unit" in data:
            return validate_uom_compatibility(data["display_unit"], data["base_unit"], v)
        return v


class ItemUpdate(BaseModel):
    name: str | None = None
    item_type: ItemType | None = None
    base_unit: str | None = None
    display_unit: str | None = None
    conversion_factor: Decimal | None = None
    gst_rate: Decimal | None = None
    reorder_level: Decimal | None = Field(default=None, ge=Decimal("0.0000"))
    hsn_code: str | None = None
    is_active: bool | None = None


class ItemResponse(BaseModel):
    id: uuid.UUID
    sku: str
    name: str
    item_type: ItemType
    base_unit: str
    display_unit: str
    conversion_factor: Decimal
    gst_rate: Decimal
    reorder_level: Decimal = Decimal("0.0000")
    hsn_code: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ItemListResponse(BaseModel):
    items: list[ItemResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Product Variants Schemas
# ---------------------------------------------------------------------------
class ProductVariantCreate(BaseModel):
    item_id: uuid.UUID
    bom_id: uuid.UUID | None = None
    pack_weight_g: Decimal = Field(..., gt=Decimal("0.0000"), description="Net weight in grams (e.g. 200.0000 or 500.0000)")
    packets_per_carton: Decimal = Field(default=Decimal("20.0000"), gt=Decimal("0.0000"))
    selling_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    shelf_life_days: int = Field(default=90, gt=0)
    is_active: bool = True


class ProductVariantUpdate(BaseModel):
    bom_id: uuid.UUID | None = None
    pack_weight_g: Decimal | None = None
    packets_per_carton: Decimal | None = None
    selling_price: Decimal | None = None
    shelf_life_days: int | None = None
    is_active: bool | None = None


class ProductVariantResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    bom_id: uuid.UUID | None = None
    pack_weight_g: Decimal
    packets_per_carton: Decimal
    selling_price: Decimal
    shelf_life_days: int
    is_active: bool
    created_at: datetime

    # Embedded item details
    item: ItemResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class ProductVariantListResponse(BaseModel):
    items: list[ProductVariantResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Customer Schemas
# ---------------------------------------------------------------------------
class CustomerCreate(BaseModel):
    name: str = Field(..., max_length=255)
    customer_type: CustomerType = CustomerType.RETAILER
    state_code: str = Field(default="TN", min_length=2, max_length=2)
    gstin: str | None = Field(default=None, max_length=15)
    credit_limit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class CustomerUpdate(BaseModel):
    name: str | None = None
    customer_type: CustomerType | None = None
    state_code: str | None = None
    gstin: str | None = None
    credit_limit: Decimal | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    is_active: bool | None = None


class CustomerResponse(BaseModel):
    id: uuid.UUID
    name: str
    customer_type: CustomerType
    state_code: str
    gstin: str | None = None
    credit_limit: Decimal
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CustomerListResponse(BaseModel):
    items: list[CustomerResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Supplier Schemas
# ---------------------------------------------------------------------------
class SupplierCreate(BaseModel):
    name: str = Field(..., max_length=255)
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str = Field(default="TN", min_length=2, max_length=2)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class SupplierUpdate(BaseModel):
    name: str | None = None
    gstin: str | None = None
    state_code: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    is_active: bool | None = None


class SupplierResponse(BaseModel):
    id: uuid.UUID
    name: str
    gstin: str | None = None
    state_code: str
    contact_name: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SupplierListResponse(BaseModel):
    items: list[SupplierResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
