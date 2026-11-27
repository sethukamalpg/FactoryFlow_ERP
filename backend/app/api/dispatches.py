"""Phase 11: Dispatches API — POST /api/dispatches, GET /api/dispatches/{id}."""
from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.sales import Dispatch, DispatchLine, Invoice
from app.models.users import User, UserRole
from app.schemas.sales import BatchAllocationDetail, DispatchCreate, DispatchLineDetail, DispatchResponse
from app.services.audit_service import serialize_audit_data
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.sales_service import dispatch_invoice

router = APIRouter()

_dispatch_writers = require_roles(UserRole.ADMIN, UserRole.OWNER)
_dispatch_readers = require_roles(UserRole.ADMIN, UserRole.OWNER, UserRole.AUDITOR)


class DirectDispatchCreate(DispatchCreate):
    invoice_id: uuid.UUID = Field(..., description="Target invoice ID to dispatch")


@router.post("", response_model=DispatchResponse, status_code=status.HTTP_201_CREATED)
def create_dispatch_endpoint(
    payload: DirectDispatchCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_dispatch_writers),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> DispatchResponse:
    """Create a new dispatch for an invoice using true FEFO depletion.
    Supports Idempotency-Key header.
    """
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint="/api/dispatches",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return DispatchResponse.model_validate(check_res.cached_body)

    sub_payload = DispatchCreate(
        dispatch_date=payload.dispatch_date,
        vehicle_number=payload.vehicle_number,
        driver_name=payload.driver_name,
        notes=payload.notes,
    )
    resp = dispatch_invoice(db, invoice_id=payload.invoice_id, payload=sub_payload, current_user=current_user)

    if idempotency_key:
        store_idempotency_response(
            db,
            client_uuid=idempotency_key,
            response_status=201,
            response_body=resp.model_dump(),
        )

    db.commit()
    return resp


def _build_dispatch_response(disp: Dispatch) -> DispatchResponse:
    invoice = disp.invoice
    customer = invoice.customer if invoice else None

    lines_detail: list[DispatchLineDetail] = []
    for dl in disp.lines:
        batch_allocs = [
            BatchAllocationDetail(
                fifo_cost_layer_id=b.fifo_cost_layer_id,
                batch_code=b.batch_code,
                expiry_date=b.fifo_cost_layer.expiry_date if b.fifo_cost_layer else None,
                qty_allocated_base=b.qty_allocated_base,
                unit_cost_base=b.unit_cost_base,
            )
            for b in dl.batch_allocations
        ]
        lines_detail.append(
            DispatchLineDetail(
                id=dl.id,
                item_id=dl.item_id,
                sku=dl.item.sku,
                item_name=dl.item.name,
                qty_dispatched_base=dl.qty_dispatched_base,
                batch_allocations=batch_allocs,
            )
        )

    return DispatchResponse(
        id=disp.id,
        invoice_id=disp.invoice_id,
        invoice_number=invoice.invoice_number if invoice else "",
        customer_name=customer.name if customer else "",
        dispatch_date=disp.dispatch_date,
        vehicle_number=disp.vehicle_number,
        driver_name=disp.driver_name,
        notes=disp.notes,
        created_by=disp.created_by,
        created_at=disp.created_at,
        lines=lines_detail,
    )


@router.get("", status_code=status.HTTP_200_OK)
def list_dispatches_endpoint(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_dispatch_readers),
) -> dict[str, object]:
    """List FEFO dispatches in reverse chronological order."""
    total = db.scalar(select(func.count(Dispatch.id))) or 0
    offset = (page - 1) * page_size
    rows = db.scalars(
        select(Dispatch)
        .options(
            joinedload(Dispatch.invoice).joinedload(Invoice.customer),
            joinedload(Dispatch.lines).joinedload(DispatchLine.item),
            joinedload(Dispatch.lines).joinedload(DispatchLine.batch_allocations),
        )
        .order_by(Dispatch.dispatch_date.desc(), Dispatch.created_at.desc())
        .offset(offset)
        .limit(page_size)
    ).unique().all()
    return {
        "items": [_build_dispatch_response(d).model_dump() for d in rows],
        "total": int(total),
    }


@router.get("/{id}", response_model=DispatchResponse, status_code=status.HTTP_200_OK)
def get_dispatch_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_dispatch_readers),
) -> DispatchResponse:
    disp = db.get(Dispatch, id)
    if disp is None:
        raise HTTPException(status_code=404, detail="Dispatch not found.")
    return _build_dispatch_response(disp)
