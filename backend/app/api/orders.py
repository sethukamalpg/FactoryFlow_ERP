"""Phase 9: Sales Orders API — POST /api/orders, GET /api/orders,
GET /api/orders/{id}, GET /api/orders/{id}/availability,
and POST /api/orders/{id}/approve-invoice.
"""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.users import User, UserRole
from app.schemas.sales import (
    InvoiceResponse,
    OrderAvailabilityResponse,
    OrderCreate,
    OrderListResponse,
    OrderRejectRequest,
    OrderResponse,
    OrderUpdate,
    PartialFulfillResponse,
)
from app.services.audit_service import serialize_audit_data
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.sales_service import (
    approve_order_to_invoice,
    check_order_availability,
    create_sales_order,
    get_order_by_id,
    list_orders,
    partial_fulfill_order,
    reject_sales_order,
    update_sales_order,
)

router = APIRouter()

# RBAC:
# Writers: SALESMAN, ADMIN, OWNER (403 for PRODUCTION and AUDITOR)
# Readers: SALESMAN (own orders), ADMIN, AUDITOR, OWNER (403 for PRODUCTION)
_order_writers = require_roles(UserRole.SALESMAN, UserRole.ADMIN, UserRole.OWNER)
_order_readers = require_roles(UserRole.SALESMAN, UserRole.ADMIN, UserRole.AUDITOR, UserRole.OWNER)
_invoice_approvers = require_roles(UserRole.ADMIN, UserRole.OWNER)


# ---------------------------------------------------------------------------
# 1. POST /api/orders — Create Sales Order
# ---------------------------------------------------------------------------
@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_sales_order_endpoint(
    payload: OrderCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_order_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> OrderResponse:
    """Create a new sales order with live finished-goods stock check.
    - If available stock >= ordered: status becomes SUBMITTED.
    - If available stock < ordered: status becomes SHORTAGE_WARNING with exact shortage deficit.
    - Never crashes or rejects on shortage.
    - Returns live GST preview based on customer state code.
    - Supports Idempotency-Key header or client_uuid payload for offline sync retries.
    """
    effective_idem_key = idempotency_key or payload.client_uuid
    if effective_idem_key:
        check_res = check_idempotency(
            db,
            client_uuid=effective_idem_key,
            endpoint="/api/orders",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return OrderResponse.model_validate(check_res.cached_body)

    resp = create_sales_order(db, payload=payload, current_user=current_user)

    if effective_idem_key:
        store_idempotency_response(
            db,
            client_uuid=effective_idem_key,
            response_status=201,
            response_body=resp.model_dump(),
        )

    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 2. GET /api/orders — List Orders (Filtered & Paginated)
# ---------------------------------------------------------------------------
@router.get("", response_model=OrderListResponse, status_code=status.HTTP_200_OK)
def list_orders_endpoint(
    customer_id: uuid.UUID | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_order_readers),
) -> OrderListResponse:
    """List orders. Salesmen see only their own created orders; Admin/Auditor/Owner see all."""
    return list_orders(
        db,
        customer_id=customer_id,
        status_filter=status,
        current_user=current_user,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# 3. GET /api/orders/{id} — Retrieve Specific Order
# ---------------------------------------------------------------------------
@router.get("/{id}", response_model=OrderResponse, status_code=status.HTTP_200_OK)
def get_order_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_order_readers),
) -> OrderResponse:
    """Get single order sheet with lines and GST preview."""
    resp = get_order_by_id(db, order_id=id)
    if current_user.role == UserRole.SALESMAN and resp.created_by != current_user.id:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="Salesmen can only view their own orders.")
    return resp


# ---------------------------------------------------------------------------
# 4. GET /api/orders/{id}/availability — Live Inventory Re-check
# ---------------------------------------------------------------------------
@router.get("/{id}/availability", response_model=OrderAvailabilityResponse, status_code=status.HTTP_200_OK)
def check_order_stock_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_order_readers),
) -> OrderAvailabilityResponse:
    """Live re-evaluation of finished-goods availability for pending orders."""
    return check_order_availability(db, order_id=id)


# ---------------------------------------------------------------------------
# 5. POST /api/orders/{id}/approve-invoice — Convert Order to GST Invoice
# ---------------------------------------------------------------------------
@router.post("/{id}/approve-invoice", response_model=InvoiceResponse, status_code=status.HTTP_201_CREATED)
def approve_order_endpoint(
    id: uuid.UUID,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_approvers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> InvoiceResponse:
    """Admin approves order: checks live stock under item lock, creates immutable POSTED invoice,
    marks order INVOICED, and generates sequential INV-YYYY-xxxx number.
    """
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint=f"/api/orders/{id}/approve-invoice",
            payload={"order_id": str(id)},
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return InvoiceResponse.model_validate(check_res.cached_body)

    resp = approve_order_to_invoice(db, order_id=id, current_user=current_user)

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
# 6. PATCH /api/orders/{id} — Admin Edits Quantities / Prices Prior to Invoice
# ---------------------------------------------------------------------------
@router.patch("/{id}", response_model=OrderResponse, status_code=status.HTTP_200_OK)
def update_order_endpoint(
    id: uuid.UUID,
    payload: OrderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_approvers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> OrderResponse:
    """Admin edits pending order quantities or unit prices and recalculates live stock status."""
    resp = update_sales_order(db, order_id=id, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 7. POST /api/orders/{id}/reject — Admin Rejects / Cancels Order
# ---------------------------------------------------------------------------
@router.post("/{id}/reject", response_model=OrderResponse, status_code=status.HTTP_200_OK)
def reject_order_endpoint(
    id: uuid.UUID,
    payload: OrderRejectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_approvers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> OrderResponse:
    """Admin rejects/cancels a pending or shortage order with reason."""
    resp = reject_sales_order(db, order_id=id, reason=payload.reason, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 8. POST /api/orders/{id}/partial-fulfill — Invoice Available Stock + Backorder Rest
# ---------------------------------------------------------------------------
@router.post("/{id}/partial-fulfill", response_model=PartialFulfillResponse, status_code=status.HTTP_201_CREATED)
def partial_fulfill_order_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_approvers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> PartialFulfillResponse:
    """Partially fulfill available FG stock as a GST invoice and leave shortage as pending backorder."""
    resp = partial_fulfill_order(db, order_id=id, current_user=current_user)
    db.commit()
    return resp
