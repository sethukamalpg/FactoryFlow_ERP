"""Pydantic v2 schemas for Sales Orders, GST Invoices, Credit Notes, Payments, Dispatches, and Traceability."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.sales import PaymentMode


# ---------------------------------------------------------------------------
# Sales Order Schemas (Phase 9)
# ---------------------------------------------------------------------------
class OrderLineCreate(BaseModel):
    item_id: uuid.UUID | None = None
    product_variant_id: uuid.UUID | None = None
    ordered_qty: Decimal = Field(..., gt=Decimal("0.0000"), description="Quantity in finished good base units (packets)")
    unit_price: Decimal | None = Field(default=None, ge=Decimal("0.00"), description="Selling price per packet; defaults to variant selling price if omitted")


class OrderLineResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    sku: str
    item_name: str
    ordered_qty: Decimal
    unit_price: Decimal
    line_total: Decimal
    available_qty: Decimal = Decimal("0.0000")
    shortage_qty: Decimal = Decimal("0.0000")
    is_shortage: bool = False

    model_config = ConfigDict(from_attributes=True)


class GSTBreakdown(BaseModel):
    taxable_amount: Decimal
    gst_rate: Decimal
    is_intra_state: bool
    cgst_rate: Decimal
    cgst_amount: Decimal
    sgst_rate: Decimal
    sgst_amount: Decimal
    igst_rate: Decimal
    igst_amount: Decimal
    total_gst: Decimal
    grand_total: Decimal


class OrderCreate(BaseModel):
    customer_id: uuid.UUID
    client_uuid: str | None = Field(default=None, description="Client-generated UUID for offline mobile deduplication")
    order_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    lines: list[OrderLineCreate] = Field(..., min_length=1)


class OrderLineUpdate(BaseModel):
    line_id: uuid.UUID | None = None
    item_id: uuid.UUID | None = None
    ordered_qty: Decimal = Field(..., gt=Decimal("0.0000"))
    unit_price: Decimal = Field(..., ge=Decimal("0.00"))


class OrderUpdate(BaseModel):
    notes: str | None = Field(default=None, max_length=500)
    lines: list[OrderLineUpdate] = Field(..., min_length=1)


class OrderRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class PartialFulfillResponse(BaseModel):
    invoice: "InvoiceResponse"
    backorder: "OrderResponse | None" = None
    fulfilled_qty: Decimal
    backorder_qty: Decimal


class OrderResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    customer_state_code: str
    order_date: date
    status: str
    availability: str = "AVAILABLE"
    shortage_qty: Decimal = Decimal("0.0000")
    notes: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    lines: list[OrderLineResponse] = Field(default_factory=list)
    gst_preview: GSTBreakdown | None = None

    model_config = ConfigDict(from_attributes=True)


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class OrderAvailabilityLine(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    ordered_qty: Decimal
    available_qty: Decimal
    shortage_qty: Decimal
    is_available: bool


class OrderAvailabilityResponse(BaseModel):
    order_id: uuid.UUID
    can_fulfill: bool
    total_shortage_qty: Decimal
    lines: list[OrderAvailabilityLine]


# ---------------------------------------------------------------------------
# Invoice Schemas (Phase 10)
# ---------------------------------------------------------------------------
class InvoiceLineResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    sku: str
    item_name: str
    qty: Decimal
    unit_price: Decimal
    taxable_amount: Decimal
    gst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    line_total: Decimal
    batch_code: str | None = None

    model_config = ConfigDict(from_attributes=True)


class InvoiceResponse(BaseModel):
    id: uuid.UUID
    invoice_number: str
    sales_order_id: uuid.UUID | None = None
    customer_id: uuid.UUID
    customer_name: str
    customer_state_code: str
    customer_gstin: str | None = None
    invoice_date: date
    status: str
    is_dispatched: bool = False
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    grand_total: Decimal
    amount_paid: Decimal = Decimal("0.00")
    credit_note_total: Decimal = Decimal("0.00")
    balance_due: Decimal = Decimal("0.00")
    notes: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    lines: list[InvoiceLineResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class InvoiceListResponse(BaseModel):
    items: list[InvoiceResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Credit Note Schemas (Phase 10)
# ---------------------------------------------------------------------------
class CreditNoteCreate(BaseModel):
    reason: str = Field(..., max_length=500)
    return_condition: str = Field(
        default="SALEABLE",
        max_length=255,
        description="Verified condition of returned goods (must be SALEABLE to restock)",
    )
    amount: Decimal | None = Field(default=None, gt=Decimal("0.00"), description="Optional credit amount; defaults to full remaining balance if omitted")
    restock_items: bool = Field(default=False, description="If True, returns verified saleable goods to stock_ledger & FIFO cost layers")


class CreditNoteResponse(BaseModel):
    id: uuid.UUID
    credit_note_number: str
    invoice_id: uuid.UUID
    invoice_number: str
    credit_date: date
    reason: str
    return_condition: str | None = None
    restock_items: bool
    total_credit_amount: Decimal
    created_by: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Payment Schemas (Phase 10)
# ---------------------------------------------------------------------------
class PaymentCreate(BaseModel):
    invoice_id: uuid.UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    mode: PaymentMode = PaymentMode.CASH
    reference_no: str | None = Field(default=None, max_length=64)
    payment_date: date | None = None
    notes: str | None = Field(default=None, max_length=255)


class PaymentResponse(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    customer_name: str
    payment_date: date
    amount: Decimal
    mode: str
    reference_no: str | None = None
    notes: str | None = None
    invoice_balance_due_after: Decimal
    created_by: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CustomerReceivableInvoice(BaseModel):
    invoice_id: uuid.UUID
    invoice_number: str
    invoice_date: date
    grand_total: Decimal
    credit_note_total: Decimal
    amount_paid: Decimal
    balance_due: Decimal
    status: str
    days_overdue: int


class CustomerReceivablesSummary(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    credit_limit: Decimal
    total_invoiced: Decimal
    total_credit_notes: Decimal
    total_paid: Decimal
    outstanding_balance: Decimal
    invoices: list[CustomerReceivableInvoice] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Dispatch & FEFO Split Schemas (Phase 11)
# ---------------------------------------------------------------------------
class DispatchCreate(BaseModel):
    dispatch_date: date | None = None
    vehicle_number: str | None = Field(default=None, max_length=32)
    driver_name: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=500)


class BatchAllocationDetail(BaseModel):
    fifo_cost_layer_id: uuid.UUID
    batch_code: str | None
    expiry_date: date | None
    qty_allocated_base: Decimal
    unit_cost_base: Decimal

    model_config = ConfigDict(from_attributes=True)


class DispatchLineDetail(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    sku: str
    item_name: str
    qty_dispatched_base: Decimal
    batch_allocations: list[BatchAllocationDetail] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class DispatchResponse(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    customer_name: str
    dispatch_date: date
    vehicle_number: str | None = None
    driver_name: str | None = None
    notes: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    lines: list[DispatchLineDetail] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Traceability Schemas (Phase 11)
# ---------------------------------------------------------------------------
class ConsumedIngredientTrace(BaseModel):
    item_id: uuid.UUID
    sku: str
    name: str
    qty_consumed_base: Decimal
    base_unit: str
    unit_cost_base: Decimal


class CustomerDispatchTrace(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    customer_state_code: str
    invoice_id: uuid.UUID
    invoice_number: str
    dispatch_id: uuid.UUID
    dispatch_date: date
    qty_received_packets: Decimal


class BatchRecallTraceabilityResponse(BaseModel):
    batch_code: str
    product_sku: str
    product_name: str
    production_run_id: uuid.UUID | None
    manufacturing_date: date | None
    expiry_date: date | None
    total_packets_produced: Decimal
    unit_cost_base: Decimal
    consumed_ingredients: list[ConsumedIngredientTrace] = Field(default_factory=list)
    downstream_customers: list[CustomerDispatchTrace] = Field(default_factory=list)
