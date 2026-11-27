"""
Phase 9, 10 & 11: Sales Orders, GST Invoices, Credit Notes, Customer Receivables,
Multi-Batch FEFO Dispatch, Traceability & Tax Invoice PDF Generation.
"""
from __future__ import annotations

import io
import math
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.inventory import FifoCostLayer, StockLedger, LedgerTxnType
from app.models.master import Customer, Item, ItemType, ProductVariant
from app.models.production import ProductionRun
from app.models.sales import (
    BatchDispatchAllocation,
    CreditNote,
    Dispatch,
    DispatchLine,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Payment,
    PaymentMode,
    SalesOrder,
    SalesOrderLine,
    SalesOrderStatus,
)
from app.models.users import User
from app.schemas.sales import (
    BatchAllocationDetail,
    BatchRecallTraceabilityResponse,
    ConsumedIngredientTrace,
    CreditNoteCreate,
    CreditNoteResponse,
    CustomerDispatchTrace,
    CustomerReceivableInvoice,
    CustomerReceivablesSummary,
    DispatchCreate,
    DispatchLineDetail,
    DispatchResponse,
    GSTBreakdown,
    InvoiceLineResponse,
    InvoiceListResponse,
    InvoiceResponse,
    OrderAvailabilityLine,
    OrderAvailabilityResponse,
    OrderCreate,
    OrderLineResponse,
    OrderListResponse,
    OrderResponse,
    OrderUpdate,
    PartialFulfillResponse,
    PaymentCreate,
    PaymentResponse,
)
from app.services.audit_service import model_to_audit_dict, record_audit_event
from app.services.gst_service import OUR_STATE_CODE, compute_gst_split, get_indian_financial_year
from app.services.inventory_service import (
    consume_stock_fifo,
    get_live_stock,
    lock_items_for_mutation,
    record_inward_movement,
)


# ---------------------------------------------------------------------------
# Order Hydration Helper
# ---------------------------------------------------------------------------
def hydrate_order(db: Session, order: SalesOrder) -> OrderResponse:
    customer: Customer = db.get(Customer, order.customer_id)
    cust_state = customer.state_code if customer else OUR_STATE_CODE

    total_taxable = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    is_intra_order = True

    lines_resp: list[OrderLineResponse] = []
    has_shortage = False

    for line in order.lines:
        item: Item = db.get(Item, line.item_id)
        live = get_live_stock(db, line.item_id)
        line_tot = (line.qty_ordered * line.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_taxable += line_tot

        shortage = max(Decimal("0.0000"), line.qty_ordered - live.qty_base)
        line_is_shortage = shortage > Decimal("0.0000")
        if line_is_shortage:
            has_shortage = True

        cgst, sgst, igst, intra = compute_gst_split(line_tot, item.gst_rate if item else Decimal("5.0000"), cust_state)
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        is_intra_order = intra

        lines_resp.append(
            OrderLineResponse(
                id=line.id,
                item_id=line.item_id,
                sku=item.sku if item else "",
                item_name=item.name if item else "",
                ordered_qty=line.qty_ordered,
                unit_price=line.unit_price,
                line_total=line_tot,
                available_qty=live.qty_base,
                shortage_qty=shortage,
                is_shortage=line_is_shortage,
            )
        )

    tot_gst = total_cgst + total_sgst + total_igst
    grand_tot = total_taxable + tot_gst
    effective_rate = (
        ((tot_gst / total_taxable) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total_taxable > Decimal("0.00")
        else Decimal("5.00")
    )
    half_rate = (effective_rate / Decimal("2")).quantize(Decimal("0.01")) if is_intra_order else Decimal("0.00")

    gst_preview = GSTBreakdown(
        taxable_amount=total_taxable,
        gst_rate=effective_rate,
        is_intra_state=is_intra_order,
        cgst_rate=half_rate,
        cgst_amount=total_cgst,
        sgst_rate=half_rate,
        sgst_amount=total_sgst,
        igst_rate=effective_rate if not is_intra_order else Decimal("0.00"),
        igst_amount=total_igst,
        total_gst=tot_gst,
        grand_total=grand_tot,
    )

    # Response status mapping:
    # If order is CONFIRMED in DB, show SUBMITTED if not invoiced
    display_status = order.status.value
    if order.status == SalesOrderStatus.CONFIRMED:
        display_status = "SUBMITTED"

    return OrderResponse(
        id=order.id,
        customer_id=order.customer_id,
        customer_name=customer.name if customer else "",
        customer_state_code=cust_state,
        order_date=order.order_date,
        status=display_status,
        availability="SHORTAGE" if (order.status == SalesOrderStatus.SHORTAGE_WARNING or has_shortage) else "AVAILABLE",
        shortage_qty=order.shortage_qty,
        notes=order.notes,
        created_by=order.created_by,
        created_at=order.created_at,
        lines=lines_resp,
        gst_preview=gst_preview,
    )


# ---------------------------------------------------------------------------
# MODULE A: SALES ORDERS & SHORTAGE HANDLING
# ---------------------------------------------------------------------------
def create_sales_order(
    db: Session,
    *,
    payload: OrderCreate,
    current_user: User,
) -> OrderResponse:
    """Create a sales order with live finished-goods shortage detection."""
    customer: Customer | None = db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Customer '{payload.customer_id}' not found.")
    if not customer.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Customer '{customer.name}' is inactive.")

    order_date = payload.order_date or date.today()

    order = SalesOrder(
        customer_id=customer.id,
        created_by=current_user.id,
        order_date=order_date,
        status=SalesOrderStatus.CONFIRMED,
        shortage_qty=Decimal("0.0000"),
        notes=payload.notes,
    )
    db.add(order)
    db.flush()

    total_shortage = Decimal("0.0000")
    has_shortage = False

    for l_in in payload.lines:
        resolved_item_id = l_in.item_id
        unit_price = l_in.unit_price

        # Resolve variant if provided
        if l_in.product_variant_id:
            variant: ProductVariant | None = db.get(ProductVariant, l_in.product_variant_id)
            if variant is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Product variant '{l_in.product_variant_id}' not found.")
            resolved_item_id = variant.item_id
            if unit_price is None:
                unit_price = variant.selling_price

        if resolved_item_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Either item_id or product_variant_id must be provided.")

        item: Item | None = db.get(Item, resolved_item_id)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Item '{resolved_item_id}' not found.")
        if not item.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item '{item.sku}' is inactive.")
        if item.item_type != ItemType.FINISHED_GOOD:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Item '{item.sku}' is not a FINISHED_GOOD.")

        if unit_price is None:
            # Default lookup from variant
            var_row = db.scalars(select(ProductVariant).where(ProductVariant.item_id == item.id)).first()
            unit_price = var_row.selling_price if var_row else Decimal("0.00")

        # Live Stock Check: Never crash or reject on shortage!
        live = get_live_stock(db, item.id)
        ordered = l_in.ordered_qty.quantize(Decimal("0.0001"))
        if live.qty_base < ordered:
            diff = ordered - live.qty_base
            total_shortage += diff
            has_shortage = True

        sol = SalesOrderLine(
            sales_order_id=order.id,
            item_id=item.id,
            qty_ordered=ordered,
            unit_price=unit_price.quantize(Decimal("0.01")),
        )
        db.add(sol)

    if has_shortage:
        order.status = SalesOrderStatus.SHORTAGE_WARNING
        order.shortage_qty = total_shortage.quantize(Decimal("0.0001"))
    else:
        order.status = SalesOrderStatus.CONFIRMED
        order.shortage_qty = Decimal("0.0000")

    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="sales_orders",
        entity_id=str(order.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(order),
    )

    return hydrate_order(db, order)


def update_sales_order(
    db: Session,
    *,
    order_id: uuid.UUID,
    payload: OrderUpdate,
    current_user: User,
) -> OrderResponse:
    """Admin edits pending/shortage order quantities or prices prior to invoicing."""
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")
    if order.status in (SalesOrderStatus.INVOICED, SalesOrderStatus.DISPATCHED, SalesOrderStatus.CANCELLED):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order in status '{order.status.value}' cannot be edited.",
        )

    before_dict = model_to_audit_dict(order)

    if payload.notes is not None:
        order.notes = payload.notes

    existing_lines_by_item = {l.item_id: l for l in order.lines}
    existing_lines_by_id = {l.id: l for l in order.lines}

    for line_upd in payload.lines:
        target = None
        if line_upd.line_id and line_upd.line_id in existing_lines_by_id:
            target = existing_lines_by_id[line_upd.line_id]
        elif line_upd.item_id and line_upd.item_id in existing_lines_by_item:
            target = existing_lines_by_item[line_upd.item_id]

        if target is not None:
            target.qty_ordered = line_upd.ordered_qty.quantize(Decimal("0.0001"))
            target.unit_price = line_upd.unit_price.quantize(Decimal("0.01"))
        elif line_upd.item_id is not None:
            item = db.get(Item, line_upd.item_id)
            if item is None or item.item_type != ItemType.FINISHED_GOOD:
                raise HTTPException(status_code=400, detail="Valid FINISHED_GOOD item required.")
            db.add(
                SalesOrderLine(
                    sales_order_id=order.id,
                    item_id=item.id,
                    qty_ordered=line_upd.ordered_qty.quantize(Decimal("0.0001")),
                    unit_price=line_upd.unit_price.quantize(Decimal("0.01")),
                )
            )
    db.flush()
    db.refresh(order)

    # Recompute stock availability
    total_shortage = Decimal("0.0000")
    has_shortage = False
    for line in order.lines:
        live = get_live_stock(db, line.item_id)
        if live.qty_base < line.qty_ordered:
            has_shortage = True
            total_shortage += line.qty_ordered - live.qty_base

    if has_shortage:
        order.status = SalesOrderStatus.SHORTAGE_WARNING
        order.shortage_qty = total_shortage.quantize(Decimal("0.0001"))
    else:
        order.status = SalesOrderStatus.CONFIRMED
        order.shortage_qty = Decimal("0.0000")

    db.flush()
    record_audit_event(
        db,
        action="UPDATE",
        entity_type="sales_orders",
        entity_id=str(order.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(order),
    )
    return hydrate_order(db, order)


def reject_sales_order(
    db: Session,
    *,
    order_id: uuid.UUID,
    reason: str,
    current_user: User,
) -> OrderResponse:
    """Admin rejects/cancels a pending sales order prior to invoicing."""
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")
    if order.status in (SalesOrderStatus.INVOICED, SalesOrderStatus.DISPATCHED):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Already invoiced/dispatched orders cannot be rejected. Issue a Credit Note on the invoice instead.",
        )
    if order.status == SalesOrderStatus.CANCELLED:
        return hydrate_order(db, order)

    before_dict = model_to_audit_dict(order)
    order.status = SalesOrderStatus.CANCELLED
    order.notes = f"[REJECTED: {reason.strip()}]" + (f" {order.notes}" if order.notes else "")
    db.flush()

    record_audit_event(
        db,
        action="CANCEL",
        entity_type="sales_orders",
        entity_id=str(order.id),
        user_id=current_user.id,
        role=current_user.role.value,
        before_json=before_dict,
        after_json=model_to_audit_dict(order),
    )
    return hydrate_order(db, order)


def get_order_by_id(db: Session, order_id: uuid.UUID) -> OrderResponse:
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")
    return hydrate_order(db, order)


def list_orders(
    db: Session,
    *,
    customer_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    current_user: User | None = None,
    page: int = 1,
    page_size: int = 50,
) -> OrderListResponse:
    query = select(SalesOrder)

    if current_user and current_user.role.value == "SALESMAN":
        query = query.where(SalesOrder.created_by == current_user.id)

    if customer_id is not None:
        query = query.where(SalesOrder.customer_id == customer_id)

    if status_filter:
        s_upper = status_filter.upper().strip()
        if s_upper in ("SUBMITTED", "CONFIRMED"):
            query = query.where(SalesOrder.status == SalesOrderStatus.CONFIRMED)
        elif s_upper in ("APPROVED", "INVOICED"):
            query = query.where(SalesOrder.status == SalesOrderStatus.INVOICED)
        elif s_upper == "SHORTAGE_WARNING":
            query = query.where(SalesOrder.status == SalesOrderStatus.SHORTAGE_WARNING)
        elif s_upper == "DISPATCHED":
            query = query.where(SalesOrder.status == SalesOrderStatus.DISPATCHED)
        elif s_upper == "CANCELLED":
            query = query.where(SalesOrder.status == SalesOrderStatus.CANCELLED)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    orders = db.scalars(query.order_by(SalesOrder.order_date.desc(), SalesOrder.created_at.desc()).offset(offset).limit(page_size)).all()
    items = [hydrate_order(db, o) for o in orders]

    return OrderListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def check_order_availability(db: Session, order_id: uuid.UUID) -> OrderAvailabilityResponse:
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")

    can_fulfill = True
    total_shortage = Decimal("0.0000")
    lines_avail: list[OrderAvailabilityLine] = []

    for line in order.lines:
        item: Item = db.get(Item, line.item_id)
        live = get_live_stock(db, line.item_id)
        shortage = max(Decimal("0.0000"), line.qty_ordered - live.qty_base)
        line_ok = shortage == Decimal("0.0000")
        if not line_ok:
            can_fulfill = False
            total_shortage += shortage

        lines_avail.append(
            OrderAvailabilityLine(
                item_id=line.item_id,
                sku=item.sku if item else "",
                name=item.name if item else "",
                ordered_qty=line.qty_ordered,
                available_qty=live.qty_base,
                shortage_qty=shortage,
                is_available=line_ok,
            )
        )

    return OrderAvailabilityResponse(
        order_id=order.id,
        can_fulfill=can_fulfill,
        total_shortage_qty=total_shortage.quantize(Decimal("0.0001")),
        lines=lines_avail,
    )


# ---------------------------------------------------------------------------
# MODULE B: GST INVOICES, CREDIT NOTES & PAYMENTS
# ---------------------------------------------------------------------------
def _generate_sequential_invoice_number(db: Session, ref_date: date | None = None) -> str:
    fy = get_indian_financial_year(ref_date)
    prefix = f"INV-{fy}-"
    existing_nums = db.scalars(
        select(Invoice.invoice_number).where(Invoice.invoice_number.like(f"{prefix}%"))
    ).all()
    max_seq = 0
    for num in existing_nums:
        try:
            max_seq = max(max_seq, int(num.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    return f"{prefix}{max(max_seq, len(existing_nums)) + 1:04d}"


def _generate_sequential_credit_note_number(db: Session, ref_date: date | None = None) -> str:
    fy = get_indian_financial_year(ref_date)
    prefix = f"CN-{fy}-"
    existing_nums = db.scalars(
        select(CreditNote.credit_note_number).where(CreditNote.credit_note_number.like(f"{prefix}%"))
    ).all()
    max_seq = 0
    for num in existing_nums:
        try:
            max_seq = max(max_seq, int(num.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    return f"{prefix}{max(max_seq, len(existing_nums)) + 1:04d}"


def hydrate_invoice(db: Session, invoice: Invoice) -> InvoiceResponse:
    customer: Customer = db.get(Customer, invoice.customer_id)
    is_dispatched = len(invoice.dispatches) > 0

    amount_paid = sum((p.amount for p in invoice.payments), Decimal("0.00"))
    credit_notes_total = sum((cn.total_credit_amount for cn in invoice.credit_notes), Decimal("0.00"))
    balance_due = max(Decimal("0.00"), invoice.grand_total - credit_notes_total - amount_paid)

    lines_resp: list[InvoiceLineResponse] = []
    for l in invoice.lines:
        item: Item = db.get(Item, l.item_id)
        lines_resp.append(
            InvoiceLineResponse(
                id=l.id,
                item_id=l.item_id,
                sku=item.sku if item else "",
                item_name=item.name if item else "",
                qty=l.qty,
                unit_price=l.unit_price,
                taxable_amount=l.taxable_amount,
                gst_rate=l.gst_rate,
                cgst_amount=l.cgst_amount,
                sgst_amount=l.sgst_amount,
                igst_amount=l.igst_amount,
                line_total=l.line_total,
                batch_code=l.batch_code,
            )
        )

    return InvoiceResponse(
        id=invoice.id,
        invoice_number=invoice.invoice_number,
        sales_order_id=invoice.sales_order_id,
        customer_id=invoice.customer_id,
        customer_name=customer.name if customer else "",
        customer_state_code=customer.state_code if customer else OUR_STATE_CODE,
        customer_gstin=customer.gstin if customer else None,
        invoice_date=invoice.invoice_date,
        status=invoice.status.value,
        is_dispatched=is_dispatched,
        taxable_amount=invoice.taxable_amount,
        cgst_amount=invoice.cgst_amount,
        sgst_amount=invoice.sgst_amount,
        igst_amount=invoice.igst_amount,
        grand_total=invoice.grand_total,
        amount_paid=amount_paid.quantize(Decimal("0.01")),
        credit_note_total=credit_notes_total.quantize(Decimal("0.01")),
        balance_due=balance_due.quantize(Decimal("0.01")),
        notes=invoice.notes,
        created_by=invoice.created_by,
        created_at=invoice.created_at,
        lines=lines_resp,
    )


def approve_order_to_invoice(
    db: Session,
    *,
    order_id: uuid.UUID,
    current_user: User,
) -> InvoiceResponse:
    """Approve a sales order, verify finished goods stock, and raise an immutable GST Invoice."""
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")
    if order.status in (SalesOrderStatus.INVOICED, SalesOrderStatus.DISPATCHED):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Order is already invoiced.")
    if order.status == SalesOrderStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot invoice a cancelled order.")

    customer = db.get(Customer, order.customer_id)
    if customer is None or not customer.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Customer is inactive or missing.")

    # Lock finished-good items in ascending order
    item_ids = [line.item_id for line in order.lines]
    lock_items_for_mutation(db, item_ids)

    # Check live stock for every line
    for line in order.lines:
        item = db.get(Item, line.item_id)
        live = get_live_stock(db, line.item_id)
        if live.qty_base < line.qty_ordered:
            deficit = line.qty_ordered - live.qty_base
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Cannot approve invoice: Insufficient stock for '{item.name}' ({item.sku}). "
                    f"Ordered {line.qty_ordered} pkt, available {live.qty_base} pkt (shortage: {deficit} pkt)."
                ),
            )

    inv_num = _generate_sequential_invoice_number(db)
    invoice = Invoice(
        sales_order_id=order.id,
        customer_id=customer.id,
        created_by=current_user.id,
        invoice_number=inv_num,
        invoice_date=date.today(),
        status=InvoiceStatus.POSTED,
        taxable_amount=Decimal("0.00"),
        cgst_amount=Decimal("0.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("0.00"),
        grand_total=Decimal("0.00"),
        notes=order.notes,
    )
    db.add(invoice)
    db.flush()

    total_taxable = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    grand_total = Decimal("0.00")

    for line in order.lines:
        item = db.get(Item, line.item_id)
        taxable_val = (line.qty_ordered * line.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cgst, sgst, igst, _ = compute_gst_split(taxable_val, item.gst_rate, customer.state_code)
        line_total = taxable_val + cgst + sgst + igst

        total_taxable += taxable_val
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        grand_total += line_total

        inv_line = InvoiceLine(
            invoice_id=invoice.id,
            item_id=item.id,
            qty=line.qty_ordered,
            unit_price=line.unit_price,
            taxable_amount=taxable_val,
            gst_rate=item.gst_rate,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
            line_total=line_total,
        )
        db.add(inv_line)

    invoice.taxable_amount = total_taxable
    invoice.cgst_amount = total_cgst
    invoice.sgst_amount = total_sgst
    invoice.igst_amount = total_igst
    invoice.grand_total = grand_total

    # Mark order invoiced
    order.status = SalesOrderStatus.INVOICED
    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="invoices",
        entity_id=str(invoice.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(invoice),
    )

    return hydrate_invoice(db, invoice)


def partial_fulfill_order(
    db: Session,
    *,
    order_id: uuid.UUID,
    current_user: User,
) -> PartialFulfillResponse:
    """Fulfill available finished-goods stock as a GST Invoice and spawn a pending backorder
    for any unfulfilled shortage quantity. Never invoices unavailable stock."""
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order '{order_id}' not found.")
    if order.status in (SalesOrderStatus.INVOICED, SalesOrderStatus.DISPATCHED, SalesOrderStatus.CANCELLED):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order in status '{order.status.value}' cannot be partially fulfilled.",
        )

    customer = db.get(Customer, order.customer_id)
    if customer is None or not customer.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Customer is inactive or missing.")

    lock_items_for_mutation(db, [l.item_id for l in order.lines])

    fulfilled_items: list[tuple[SalesOrderLine, Decimal]] = []
    backorder_items: list[tuple[SalesOrderLine, Decimal]] = []
    total_fulfilled = Decimal("0.0000")
    total_backorder = Decimal("0.0000")

    for line in order.lines:
        live = get_live_stock(db, line.item_id)
        avail = max(Decimal("0.0000"), live.qty_base)
        qty_to_bill = min(line.qty_ordered, avail).quantize(Decimal("0.0001"))
        rem = (line.qty_ordered - qty_to_bill).quantize(Decimal("0.0001"))
        if qty_to_bill > Decimal("0.0000"):
            fulfilled_items.append((line, qty_to_bill))
            total_fulfilled += qty_to_bill
        if rem > Decimal("0.0000"):
            backorder_items.append((line, rem))
            total_backorder += rem

    if total_fulfilled <= Decimal("0.0000"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Zero finished-goods stock available to partially fulfill this order.",
        )

    inv_num = _generate_sequential_invoice_number(db)
    invoice = Invoice(
        sales_order_id=order.id,
        customer_id=customer.id,
        created_by=current_user.id,
        invoice_number=inv_num,
        invoice_date=date.today(),
        status=InvoiceStatus.POSTED,
        taxable_amount=Decimal("0.00"),
        cgst_amount=Decimal("0.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("0.00"),
        grand_total=Decimal("0.00"),
        notes=f"Partial fulfillment of order {order.id}",
    )
    db.add(invoice)
    db.flush()

    total_taxable = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    grand_total = Decimal("0.00")

    for line, qty_bill in fulfilled_items:
        item = db.get(Item, line.item_id)
        taxable_val = (qty_bill * line.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cgst, sgst, igst, _ = compute_gst_split(taxable_val, item.gst_rate, customer.state_code)
        line_total = taxable_val + cgst + sgst + igst

        total_taxable += taxable_val
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst
        grand_total += line_total

        db.add(
            InvoiceLine(
                invoice_id=invoice.id,
                item_id=item.id,
                qty=qty_bill,
                unit_price=line.unit_price,
                taxable_amount=taxable_val,
                gst_rate=item.gst_rate,
                cgst_amount=cgst,
                sgst_amount=sgst,
                igst_amount=igst,
                line_total=line_total,
            )
        )
        # Keep original order line matched to invoiced quantity
        line.qty_ordered = qty_bill

    invoice.taxable_amount = total_taxable
    invoice.cgst_amount = total_cgst
    invoice.sgst_amount = total_sgst
    invoice.igst_amount = total_igst
    invoice.grand_total = grand_total
    order.status = SalesOrderStatus.INVOICED
    order.shortage_qty = Decimal("0.0000")
    db.flush()

    backorder_resp: OrderResponse | None = None
    if backorder_items:
        backorder = SalesOrder(
            customer_id=order.customer_id,
            created_by=order.created_by,
            order_date=date.today(),
            status=SalesOrderStatus.SHORTAGE_WARNING,
            shortage_qty=total_backorder.quantize(Decimal("0.0001")),
            notes=f"Pending backorder from partial fulfillment of {inv_num}",
        )
        db.add(backorder)
        db.flush()
        for src_line, bo_qty in backorder_items:
            db.add(
                SalesOrderLine(
                    sales_order_id=backorder.id,
                    item_id=src_line.item_id,
                    qty_ordered=bo_qty,
                    unit_price=src_line.unit_price,
                )
            )
        db.flush()
        db.refresh(backorder)
        backorder_resp = hydrate_order(db, backorder)

    record_audit_event(
        db,
        action="CREATE",
        entity_type="invoices",
        entity_id=str(invoice.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json={
            **model_to_audit_dict(invoice),
            "partial_fulfill": True,
            "backorder_qty": str(total_backorder),
        },
    )

    return PartialFulfillResponse(
        invoice=hydrate_invoice(db, invoice),
        backorder=backorder_resp,
        fulfilled_qty=total_fulfilled.quantize(Decimal("0.0001")),
        backorder_qty=total_backorder.quantize(Decimal("0.0001")),
    )


def get_invoice_by_id(db: Session, invoice_id: uuid.UUID) -> InvoiceResponse:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice '{invoice_id}' not found.")
    return hydrate_invoice(db, invoice)


def list_invoices(
    db: Session,
    *,
    customer_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    current_user: User | None = None,
    page: int = 1,
    page_size: int = 50,
) -> InvoiceListResponse:
    query = select(Invoice)
    if current_user and current_user.role.value == "SALESMAN":
        query = query.outerjoin(SalesOrder, Invoice.sales_order_id == SalesOrder.id).where(
            (SalesOrder.created_by == current_user.id) | (Invoice.created_by == current_user.id)
        )
    if customer_id is not None:
        query = query.where(Invoice.customer_id == customer_id)
    if status_filter:
        query = query.where(Invoice.status == status_filter)

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    total_pages = math.ceil(total / page_size) if total > 0 else 1
    offset = (page - 1) * page_size

    invoices = db.scalars(query.order_by(Invoice.invoice_date.desc(), Invoice.created_at.desc()).offset(offset).limit(page_size)).all()
    items = [hydrate_invoice(db, inv) for inv in invoices]

    return InvoiceListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def create_credit_note(
    db: Session,
    *,
    invoice_id: uuid.UUID,
    payload: CreditNoteCreate,
    current_user: User,
) -> CreditNoteResponse:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice '{invoice_id}' not found.")
    if invoice.status == InvoiceStatus.CANCELLED_BY_CN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invoice '{invoice.invoice_number}' is already cancelled by a Credit Note.",
        )

    condition_norm = (payload.return_condition or "SALEABLE").strip()
    if payload.restock_items:
        if not invoice.dispatches:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot restock items for an invoice that has not been dispatched.",
            )
        if any(bad in condition_norm.upper() for bad in ("DAMAGED", "SPOILED", "UNSALEABLE", "EXPIRED", "REJECTED")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Returned goods with condition '{condition_norm}' cannot be restocked to saleable finished-goods stock.",
            )

    credit_amount = payload.amount if payload.amount is not None else invoice.grand_total
    credit_amount = credit_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    existing_cn_total = sum((c.total_credit_amount for c in invoice.credit_notes), Decimal("0.00"))
    if existing_cn_total + credit_amount > invoice.grand_total:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credit Note total cannot exceed invoice grand total.",
        )

    cn_num = _generate_sequential_credit_note_number(db)
    cn = CreditNote(
        invoice_id=invoice.id,
        created_by=current_user.id,
        credit_note_number=cn_num,
        credit_date=date.today(),
        reason=payload.reason,
        return_condition=condition_norm,
        restock_items=payload.restock_items,
        total_credit_amount=credit_amount,
    )
    db.add(cn)
    db.flush()

    # Reversal update
    if existing_cn_total + credit_amount >= invoice.grand_total:
        invoice.status = InvoiceStatus.CANCELLED_BY_CN

    # Atomically return verified saleable stock using original dispatch cost where available
    if payload.restock_items:
        alloc_cost_by_item: dict[uuid.UUID, Decimal] = {}
        for disp in invoice.dispatches:
            for dl in disp.lines:
                if dl.batch_allocations:
                    alloc_cost_by_item[dl.item_id] = dl.batch_allocations[0].unit_cost_base

        for line in invoice.lines:
            restore_cost = alloc_cost_by_item.get(line.item_id) or line.unit_price
            record_inward_movement(
                db,
                item_id=line.item_id,
                txn_type=LedgerTxnType.CREDIT_NOTE_RETURN,
                qty_base=line.qty,
                unit_cost_base=restore_cost,
                batch_code=line.batch_code,
                ref_type="CREDIT_NOTE",
                ref_id=cn.id,
                created_by=current_user.id,
            )

    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="credit_notes",
        entity_id=str(cn.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(cn),
    )

    return CreditNoteResponse(
        id=cn.id,
        credit_note_number=cn.credit_note_number,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        credit_date=cn.credit_date,
        reason=cn.reason,
        return_condition=cn.return_condition,
        restock_items=cn.restock_items,
        total_credit_amount=cn.total_credit_amount,
        created_by=cn.created_by,
        created_at=cn.created_at,
    )


def record_payment(
    db: Session,
    *,
    payload: PaymentCreate,
    current_user: User,
) -> PaymentResponse:
    invoice = db.get(Invoice, payload.invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice '{payload.invoice_id}' not found.")

    amount = payload.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # Balance due calculation
    existing_paid = sum((p.amount for p in invoice.payments), Decimal("0.00"))
    credit_notes = sum((cn.total_credit_amount for cn in invoice.credit_notes), Decimal("0.00"))
    balance_due = max(Decimal("0.00"), invoice.grand_total - credit_notes - existing_paid)

    if amount > balance_due:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment amount ₹{amount} exceeds remaining invoice balance due of ₹{balance_due}.",
        )

    pay = Payment(
        invoice_id=invoice.id,
        created_by=current_user.id,
        payment_date=payload.payment_date or date.today(),
        amount=amount,
        mode=payload.mode,
        reference_no=payload.reference_no,
        notes=payload.notes,
    )
    db.add(pay)
    db.flush()

    new_balance = balance_due - amount
    customer = db.get(Customer, invoice.customer_id)

    record_audit_event(
        db,
        action="CREATE",
        entity_type="payments",
        entity_id=str(pay.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(pay),
    )

    return PaymentResponse(
        id=pay.id,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        customer_name=customer.name if customer else "",
        payment_date=pay.payment_date,
        amount=pay.amount,
        mode=pay.mode.value,
        reference_no=pay.reference_no,
        notes=pay.notes,
        invoice_balance_due_after=new_balance.quantize(Decimal("0.01")),
        created_by=pay.created_by,
        created_at=pay.created_at,
    )


def get_customer_receivables(db: Session, customer_id: uuid.UUID) -> CustomerReceivablesSummary:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Customer '{customer_id}' not found.")

    invoices = db.scalars(select(Invoice).where(Invoice.customer_id == customer.id)).all()

    total_invoiced = Decimal("0.00")
    total_cn = Decimal("0.00")
    total_paid = Decimal("0.00")
    receivable_invoices: list[CustomerReceivableInvoice] = []

    today = date.today()

    for inv in invoices:
        inv_paid = sum((p.amount for p in inv.payments), Decimal("0.00"))
        inv_cn = sum((c.total_credit_amount for c in inv.credit_notes), Decimal("0.00"))
        inv_bal = max(Decimal("0.00"), inv.grand_total - inv_cn - inv_paid)

        total_invoiced += inv.grand_total
        total_cn += inv_cn
        total_paid += inv_paid

        days_overdue = max(0, (today - inv.invoice_date).days)

        receivable_invoices.append(
            CustomerReceivableInvoice(
                invoice_id=inv.id,
                invoice_number=inv.invoice_number,
                invoice_date=inv.invoice_date,
                grand_total=inv.grand_total,
                credit_note_total=inv_cn,
                amount_paid=inv_paid,
                balance_due=inv_bal,
                status=inv.status.value,
                days_overdue=days_overdue,
            )
        )

    outstanding = max(Decimal("0.00"), total_invoiced - total_cn - total_paid)

    return CustomerReceivablesSummary(
        customer_id=customer.id,
        customer_name=customer.name,
        credit_limit=customer.credit_limit,
        total_invoiced=total_invoiced.quantize(Decimal("0.01")),
        total_credit_notes=total_cn.quantize(Decimal("0.01")),
        total_paid=total_paid.quantize(Decimal("0.01")),
        outstanding_balance=outstanding.quantize(Decimal("0.01")),
        invoices=receivable_invoices,
    )


# ---------------------------------------------------------------------------
# MODULE C: MULTI-BATCH FEFO DISPATCH & TRACEABILITY
# ---------------------------------------------------------------------------
def dispatch_invoice(
    db: Session,
    *,
    invoice_id: uuid.UUID,
    payload: DispatchCreate,
    current_user: User,
) -> DispatchResponse:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice '{invoice_id}' not found.")
    if invoice.status == InvoiceStatus.CANCELLED_BY_CN:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot dispatch a cancelled invoice.")

    # Prevent double dispatch
    if invoice.dispatches:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice '{invoice.invoice_number}' has already been dispatched.",
        )

    customer = db.get(Customer, invoice.customer_id)

    # Lock items in deterministic order
    item_ids = [line.item_id for line in invoice.lines]
    lock_items_for_mutation(db, item_ids)

    disp = Dispatch(
        invoice_id=invoice.id,
        created_by=current_user.id,
        dispatch_date=payload.dispatch_date or date.today(),
        vehicle_number=payload.vehicle_number,
        driver_name=payload.driver_name,
        notes=payload.notes,
    )
    db.add(disp)
    db.flush()

    line_details: list[DispatchLineDetail] = []

    for inv_line in invoice.lines:
        item = db.get(Item, inv_line.item_id)

        # Deplete via TRUE FEFO (earliest expiry first)
        cons_result = consume_stock_fifo(
            db,
            item_id=item.id,
            txn_type="DISPATCH",
            qty_base=inv_line.qty,
            ref_type="DISPATCH",
            ref_id=disp.id,
            created_by=current_user.id,
            use_fefo=True,
        )

        dl = DispatchLine(
            dispatch_id=disp.id,
            invoice_line_id=inv_line.id,
            item_id=item.id,
            qty_dispatched_base=inv_line.qty,
        )
        db.add(dl)
        db.flush()

        batch_allocs: list[BatchAllocationDetail] = []
        used_batches: list[str] = []

        for alloc in cons_result.allocations:
            bda = BatchDispatchAllocation(
                dispatch_line_id=dl.id,
                fifo_cost_layer_id=alloc.layer_id,
                batch_code=alloc.batch_code,
                qty_allocated_base=alloc.allocated_qty_base,
                unit_cost_base=alloc.unit_cost_base,
            )
            db.add(bda)

            batch_allocs.append(
                BatchAllocationDetail(
                    fifo_cost_layer_id=alloc.layer_id,
                    batch_code=alloc.batch_code,
                    expiry_date=alloc.expiry_date,
                    qty_allocated_base=alloc.allocated_qty_base,
                    unit_cost_base=alloc.unit_cost_base,
                )
            )
            if alloc.batch_code and alloc.batch_code not in used_batches:
                used_batches.append(alloc.batch_code)

        # Update invoice_line batch_code for GST Invoice PDF print
        if used_batches:
            inv_line.batch_code = ", ".join(used_batches)

        line_details.append(
            DispatchLineDetail(
                id=dl.id,
                item_id=item.id,
                sku=item.sku,
                item_name=item.name,
                qty_dispatched_base=dl.qty_dispatched_base,
                batch_allocations=batch_allocs,
            )
        )

    # Mark sales order DISPATCHED
    if invoice.sales_order:
        invoice.sales_order.status = SalesOrderStatus.DISPATCHED

    db.flush()

    record_audit_event(
        db,
        action="CREATE",
        entity_type="dispatches",
        entity_id=str(disp.id),
        user_id=current_user.id,
        role=current_user.role.value,
        after_json=model_to_audit_dict(disp),
    )

    return DispatchResponse(
        id=disp.id,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        customer_name=customer.name if customer else "",
        dispatch_date=disp.dispatch_date,
        vehicle_number=disp.vehicle_number,
        driver_name=disp.driver_name,
        notes=disp.notes,
        created_by=disp.created_by,
        created_at=disp.created_at,
        lines=line_details,
    )


def trace_batch_recall(db: Session, batch_code: str) -> BatchRecallTraceabilityResponse:
    """Trace a finished good batch code upstream to BOM raw materials and downstream to customer dispatches."""
    clean_code = batch_code.strip()

    run = db.scalars(select(ProductionRun).where(ProductionRun.batch_code == clean_code)).first()

    prod_run_id = run.id if run else None
    mfg_date = run.run_date if run else None
    exp_date = run.expiry_date if run else None
    tot_packets = Decimal(run.good_output_packets) if (run and run.good_output_packets) else Decimal("0.0000")
    unit_cost = run.unit_cost_base if run else Decimal("0.000000")

    sku = ""
    p_name = ""
    if run:
        variant = db.get(ProductVariant, run.product_variant_id)
        if variant:
            item = db.get(Item, variant.item_id)
            if item:
                sku = item.sku
                p_name = item.name

    consumed_rm: list[ConsumedIngredientTrace] = []
    if run:
        for c in run.consumptions:
            item = db.get(Item, c.item_id)
            consumed_rm.append(
                ConsumedIngredientTrace(
                    item_id=c.item_id,
                    sku=item.sku if item else "",
                    name=item.name if item else "",
                    qty_consumed_base=c.actual_qty_base,
                    base_unit=item.base_unit if item else "",
                    unit_cost_base=c.unit_cost_base,
                )
            )

    # Downstream dispatches
    allocations = (
        db.query(BatchDispatchAllocation)
        .join(DispatchLine, BatchDispatchAllocation.dispatch_line_id == DispatchLine.id)
        .join(Dispatch, DispatchLine.dispatch_id == Dispatch.id)
        .join(Invoice, Dispatch.invoice_id == Invoice.id)
        .join(Customer, Invoice.customer_id == Customer.id)
        .filter(BatchDispatchAllocation.batch_code == clean_code)
        .all()
    )

    downstream: list[CustomerDispatchTrace] = []
    for a in allocations:
        dl = a.dispatch_line
        disp = dl.dispatch
        inv = disp.invoice
        cust = inv.customer
        downstream.append(
            CustomerDispatchTrace(
                customer_id=cust.id,
                customer_name=cust.name,
                customer_state_code=cust.state_code,
                invoice_id=inv.id,
                invoice_number=inv.invoice_number,
                dispatch_id=disp.id,
                dispatch_date=disp.dispatch_date,
                qty_received_packets=a.qty_allocated_base,
            )
        )

    return BatchRecallTraceabilityResponse(
        batch_code=clean_code,
        product_sku=sku,
        product_name=p_name,
        production_run_id=prod_run_id,
        manufacturing_date=mfg_date,
        expiry_date=exp_date,
        total_packets_produced=tot_packets,
        unit_cost_base=unit_cost,
        consumed_ingredients=consumed_rm,
        downstream_customers=downstream,
    )


# ---------------------------------------------------------------------------
# REPORTLAB GST TAX INVOICE PDF GENERATOR
# ---------------------------------------------------------------------------
def generate_invoice_pdf(db: Session, invoice_id: uuid.UUID) -> io.BytesIO:
    """Generate a clean, professional Indian GST Tax Invoice PDF with FEFO batch traceability."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    customer = db.get(Customer, invoice.customer_id)
    amount_paid = sum((p.amount for p in invoice.payments), Decimal("0.00"))
    credit_notes = sum((cn.total_credit_amount for cn in invoice.credit_notes), Decimal("0.00"))
    balance_due = max(Decimal("0.00"), invoice.grand_total - credit_notes - amount_paid)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    story = []
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "InvoiceTitle",
        parent=styles["Heading1"],
        fontSize=18,
        leading=22,
        alignment=1,
        textColor=colors.HexColor("#1e3a8a"),
    )
    subtitle_style = ParagraphStyle(
        "InvoiceSubTitle",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        alignment=1,
        textColor=colors.dimgrey,
    )
    bold_style = ParagraphStyle(
        "BoldText",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        fontName="Helvetica-Bold",
    )
    normal_style = ParagraphStyle(
        "NormalText",
        parent=styles["Normal"],
        fontSize=8,
        leading=11,
    )

    from app.core.config import settings
    story.append(Paragraph("TAX INVOICE", title_style))
    story.append(Paragraph(f"{settings.COMPANY_NAME} &bull; {settings.COMPANY_STATE_CODE} (State Code: 33)", subtitle_style))
    story.append(Paragraph(f"GSTIN: {settings.COMPANY_GSTIN}", subtitle_style))
    story.append(Spacer(1, 14))

    # Party Details Table
    pos_label = "Tamil Nadu (Intra-State)" if customer.state_code.upper() == OUR_STATE_CODE.upper() else f"{customer.state_code.upper()} (Inter-State)"
    party_data = [
        [
            Paragraph("<b>Billed To:</b>", normal_style),
            Paragraph("<b>Invoice Details:</b>", normal_style),
        ],
        [
            Paragraph(f"<b>{customer.name}</b><br/>Place of Supply: {pos_label}<br/>GSTIN: {customer.gstin or 'URP'}", normal_style),
            Paragraph(f"Invoice No: <b>{invoice.invoice_number}</b><br/>Date: {invoice.invoice_date}<br/>Status: {invoice.status.value}", normal_style),
        ],
    ]
    party_table = Table(party_data, colWidths=[270, 270])
    party_table.setStyle(
        TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(party_table)
    story.append(Spacer(1, 14))

    # Line Items Table (use ASCII 'Rs.' so ReportLab Helvetica WinAnsi never renders missing glyph boxes)
    is_intra = customer.state_code.upper() == OUR_STATE_CODE.upper()
    headers = ["S.No", "Item Description & Traceability", "Qty (pkt)", "Rate (Rs.)", "Taxable (Rs.)"]
    if is_intra:
        headers.extend(["CGST (Rs.)", "SGST (Rs.)"])
    else:
        headers.append("IGST (Rs.)")
    headers.append("Total (Rs.)")

    table_rows = [headers]
    for idx, line in enumerate(invoice.lines, 1):
        item = db.get(Item, line.item_id)
        batch_txt = f"<br/><font color='#0284c7'>Batch: {line.batch_code or 'Pending Dispatch'}</font>"
        desc_p = Paragraph(f"<b>{item.name}</b> (HSN: {item.hsn_code or '190590'}){batch_txt}", normal_style)

        row = [
            str(idx),
            desc_p,
            str(line.qty),
            f"{line.unit_price:.2f}",
            f"{line.taxable_amount:.2f}",
        ]
        if is_intra:
            row.extend([f"{line.cgst_amount:.2f}", f"{line.sgst_amount:.2f}"])
        else:
            row.append(f"{line.igst_amount:.2f}")
        row.append(f"{line.line_total:.2f}")
        table_rows.append(row)

    col_widths = [28, 200, 50, 52, 60]
    if is_intra:
        col_widths.extend([48, 48])
    else:
        col_widths.append(54)
    col_widths.append(54)

    item_table = Table(table_rows, colWidths=col_widths, repeatRows=1)
    item_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ])
    )
    story.append(item_table)
    story.append(Spacer(1, 14))

    # Summary Table
    summary_data = [
        ["Taxable Amount:", f"Rs. {invoice.taxable_amount:.2f}"],
    ]
    if is_intra:
        summary_data.append(["CGST (2.5%):", f"Rs. {invoice.cgst_amount:.2f}"])
        summary_data.append(["SGST (2.5%):", f"Rs. {invoice.sgst_amount:.2f}"])
    else:
        summary_data.append(["IGST (5.0%):", f"Rs. {invoice.igst_amount:.2f}"])

    summary_data.extend([
        ["Grand Total:", f"Rs. {invoice.grand_total:.2f}"],
        ["Amount Paid:", f"Rs. {amount_paid:.2f}"],
        ["Balance Due:", f"Rs. {balance_due:.2f}"],
    ])

    sum_table = Table(summary_data, colWidths=[120, 100], hAlign="RIGHT")
    sum_table.setStyle(
        TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica"),
            ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("TEXTCOLOR", (0, -1), (-1, -1), colors.HexColor("#dc2626") if balance_due > 0 else colors.HexColor("#16a34a")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("LINEABOVE", (0, 2), (-1, 2), 0.5, colors.black),
            ("LINEBELOW", (0, 2), (-1, 2), 0.5, colors.black),
        ])
    )
    story.append(sum_table)

    story.append(Spacer(1, 20))
    story.append(Paragraph("This is a computer-generated tax invoice. Dispatched with FEFO food-safety traceability.", subtitle_style))

    doc.build(story)
    buffer.seek(0)
    return buffer
