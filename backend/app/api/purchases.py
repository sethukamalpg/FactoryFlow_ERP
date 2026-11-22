"""Phase 7: Purchases API — POST /api/purchases, GET /api/purchases,
GET /api/purchases/{id}, GET /api/suppliers/{id}/purchases.
"""
from __future__ import annotations

import math
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.master import Item, ItemType, Supplier
from app.models.purchase import Purchase, PurchaseLine
from app.models.users import User, UserRole
from app.schemas.purchase import (
    PurchaseCreate,
    PurchaseLineGSTDetail,
    PurchaseListResponse,
    PurchaseResponse,
    SupplierPurchaseSummary,
)
from app.services.audit_service import serialize_audit_data
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.inventory_service import get_live_stock
from app.services.purchase_service import OUR_STATE_CODE, _compute_gst_split, create_purchase

router = APIRouter()

# RBAC
_purchase_writers = require_roles(UserRole.PRODUCTION, UserRole.ADMIN, UserRole.OWNER)
_purchase_readers = require_roles(
    UserRole.PRODUCTION, UserRole.ADMIN, UserRole.AUDITOR, UserRole.OWNER
)


# ---------------------------------------------------------------------------
# Helper: hydrate a Purchase ORM object -> PurchaseResponse
# (re-computes GST from item.gst_rate since we don't store it in DB columns)
# ---------------------------------------------------------------------------
def _hydrate_purchase(db: Session, purchase: Purchase) -> PurchaseResponse:
    supplier: Supplier = db.get(Supplier, purchase.supplier_id)
    is_intra = supplier.state_code.upper() == OUR_STATE_CODE.upper()

    total_taxable = __import__("decimal").Decimal("0.00")
    total_cgst = __import__("decimal").Decimal("0.00")
    total_sgst = __import__("decimal").Decimal("0.00")
    total_igst = __import__("decimal").Decimal("0.00")
    from decimal import Decimal, ROUND_HALF_UP

    line_details: list[PurchaseLineGSTDetail] = []
    for pl in purchase.lines:
        item: Item = db.get(Item, pl.item_id)
        conv = item.conversion_factor
        # qty_display = qty_base / conv
        qty_display = (pl.qty_base / conv).quantize(Decimal("0.0001"))
        rate = (pl.unit_cost_base * conv).quantize(Decimal("0.000001"))
        taxable_value = (qty_display * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cgst, sgst, igst = _compute_gst_split(taxable_value, item.gst_rate, is_intra)
        gst_total = cgst + sgst + igst
        line_total = taxable_value + gst_total

        total_taxable += taxable_value
        total_cgst += cgst
        total_sgst += sgst
        total_igst += igst

        line_details.append(PurchaseLineGSTDetail(
            item_id=item.id,
            sku=item.sku,
            item_name=item.name,
            qty_display=qty_display,
            display_unit=item.display_unit,
            qty_base=pl.qty_base,
            rate_per_display_unit=rate,
            unit_cost_base=pl.unit_cost_base,
            taxable_value=taxable_value,
            cgst_amount=cgst,
            sgst_amount=sgst,
            igst_amount=igst,
            gst_total=gst_total,
            line_total=line_total,
            batch_code=pl.batch_code,
            expiry_date=pl.expiry_date,
        ))

    return PurchaseResponse(
        id=purchase.id,
        supplier_id=purchase.supplier_id,
        supplier_name=supplier.name,
        supplier_state_code=supplier.state_code,
        created_by=purchase.created_by,
        purchase_date=purchase.purchase_date,
        status=purchase.status.value,
        reference_no=purchase.reference_no,
        notes=purchase.notes,
        total_taxable=total_taxable,
        total_cgst=total_cgst,
        total_sgst=total_sgst,
        total_igst=total_igst,
        total_gst=total_cgst + total_sgst + total_igst,
        grand_total=purchase.total_amount,
        lines=line_details,
        created_at=purchase.created_at,
        updated_at=purchase.updated_at,
    )


# ---------------------------------------------------------------------------
# 1. POST /api/purchases — Create purchase
# ---------------------------------------------------------------------------
@router.post("", response_model=PurchaseResponse, status_code=status.HTTP_201_CREATED)
def create_purchase_endpoint(
    purchase_in: PurchaseCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_purchase_writers),
) -> PurchaseResponse:
    """Create a new purchase order.

    Roles: PRODUCTION, ADMIN, OWNER (403 for SALESMAN, AUDITOR).
    Supports Idempotency-Key header for safe retries.
    """
    # Idempotency check
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint="/api/purchases",
            payload=serialize_audit_data(purchase_in.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return PurchaseResponse.model_validate(check_res.cached_body)

    resp = create_purchase(db, purchase_in=purchase_in, current_user=current_user)

    # Store idempotency response before commit
    if idempotency_key:
        store_idempotency_response(
            db,
            client_uuid=idempotency_key,
            response_status=201,
            response_body=resp.model_dump(),
        )

    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 2. GET /api/purchases — Paginated purchase list
# ---------------------------------------------------------------------------
@router.get("", response_model=PurchaseListResponse, status_code=status.HTTP_200_OK)
def list_purchases(
    supplier_id: uuid.UUID | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    reference_no: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_purchase_readers),
) -> PurchaseListResponse:
    """List purchases with optional filters. 403 for SALESMAN."""
    stmt = select(Purchase)
    if supplier_id:
        stmt = stmt.where(Purchase.supplier_id == supplier_id)
    if start_date:
        stmt = stmt.where(Purchase.purchase_date >= start_date)
    if end_date:
        stmt = stmt.where(Purchase.purchase_date <= end_date)
    if reference_no:
        stmt = stmt.where(Purchase.reference_no.ilike(f"%{reference_no.strip()}%"))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    offset = (page - 1) * page_size
    purchases = db.scalars(
        stmt.order_by(Purchase.purchase_date.desc(), Purchase.created_at.desc())
        .offset(offset).limit(page_size)
    ).all()

    return PurchaseListResponse(
        items=[_hydrate_purchase(db, p) for p in purchases],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 0,
    )


# ---------------------------------------------------------------------------
# 3. GET /api/purchases/{id} — Single purchase detail
# ---------------------------------------------------------------------------
@router.get("/{id}", response_model=PurchaseResponse, status_code=status.HTTP_200_OK)
def get_purchase(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_purchase_readers),
) -> PurchaseResponse:
    """Get a single purchase by ID. 403 for SALESMAN."""
    purchase = db.get(Purchase, id)
    if purchase is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Purchase not found")
    return _hydrate_purchase(db, purchase)
