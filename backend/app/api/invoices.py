"""Phase 10 & 11: GST Invoices, Credit Notes, Dispatch & PDF API.
Endpoints:
- GET /api/invoices
- GET /api/invoices/{id}
- DELETE /api/invoices/{id} -> 403 Forbidden (Immutable)
- POST /api/invoices/{id}/credit-note
- POST /api/invoices/{id}/dispatch
- GET /api/invoices/{id}/pdf
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import auditor_read_only_guard, require_roles
from app.models.users import User, UserRole
from app.schemas.sales import (
    CreditNoteCreate,
    CreditNoteResponse,
    DispatchCreate,
    DispatchResponse,
    InvoiceListResponse,
    InvoiceResponse,
)
from app.services.audit_service import serialize_audit_data
from app.services.idempotency_service import check_idempotency, store_idempotency_response
from app.services.sales_service import (
    create_credit_note,
    dispatch_invoice,
    generate_invoice_pdf,
    get_invoice_by_id,
    list_invoices,
)

router = APIRouter()

_invoice_readers = require_roles(UserRole.ADMIN, UserRole.AUDITOR, UserRole.OWNER, UserRole.SALESMAN)
_invoice_admins = require_roles(UserRole.ADMIN, UserRole.OWNER)


# ---------------------------------------------------------------------------
# 1. GET /api/invoices — List Invoices (Paginated & Filterable)
# ---------------------------------------------------------------------------
@router.get("", response_model=InvoiceListResponse, status_code=status.HTTP_200_OK)
def list_invoices_endpoint(
    customer_id: uuid.UUID | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_readers),
) -> InvoiceListResponse:
    return list_invoices(
        db,
        customer_id=customer_id,
        status_filter=status,
        current_user=current_user,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# 2. GET /api/invoices/{id} — Retrieve Invoice Details
# ---------------------------------------------------------------------------
@router.get("/{id}", response_model=InvoiceResponse, status_code=status.HTTP_200_OK)
def get_invoice_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_readers),
) -> InvoiceResponse:
    inv_resp = get_invoice_by_id(db, invoice_id=id)
    if current_user.role == UserRole.SALESMAN:
        from app.models.sales import Invoice as InvModel
        inv_obj = db.get(InvModel, id)
        order_owner = inv_obj.sales_order.created_by if (inv_obj and inv_obj.sales_order) else None
        if inv_resp.created_by != current_user.id and order_owner != current_user.id:
            raise HTTPException(status_code=403, detail="Salesmen can only view invoices for their own orders.")
    return inv_resp


# ---------------------------------------------------------------------------
# 3. DELETE /api/invoices/{id} — Immutable Invoices Forbidden
# ---------------------------------------------------------------------------
@router.delete("/{id}", status_code=status.HTTP_403_FORBIDDEN)
def delete_invoice_forbidden_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_admins),
):
    """Enforce financial immutability: Posted invoices cannot be deleted."""
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Posted invoices cannot be deleted. Issue a Credit Note instead.",
    )


# ---------------------------------------------------------------------------
# 4. POST /api/invoices/{id}/credit-note — Issue Credit Note Reversal
# ---------------------------------------------------------------------------
@router.post("/{id}/credit-note", response_model=CreditNoteResponse, status_code=status.HTTP_201_CREATED)
def issue_credit_note_endpoint(
    id: uuid.UUID,
    payload: CreditNoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_admins),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> CreditNoteResponse:
    """Create a sequential Credit Note (CN-YYYY-xxxx). Full reversal updates invoice
    status to CANCELLED_BY_CN. If restock_items=True, returns inventory to stock_ledger
    and FIFO cost layers atomically via CREDIT_NOTE_RETURN.
    """
    resp = create_credit_note(db, invoice_id=id, payload=payload, current_user=current_user)
    db.commit()
    return resp


# ---------------------------------------------------------------------------
# 5. POST /api/invoices/{id}/dispatch — Multi-Batch FEFO Dispatch
# ---------------------------------------------------------------------------
@router.post("/{id}/dispatch", response_model=DispatchResponse, status_code=status.HTTP_201_CREATED)
def dispatch_invoice_endpoint(
    id: uuid.UUID,
    payload: DispatchCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_admins),
    _auditor_check: User = Depends(auditor_read_only_guard),
) -> DispatchResponse:
    """Dispatch an invoice using true FEFO depletion.
    - Prevents double-dispatch with 409 Conflict.
    - Allocates across multiple batch layers (e.g. 50 Opening + 100 Run 1).
    - Stores batch splits in batch_dispatch_allocations.
    - Updates invoice line batch codes for printed PDF traceability.
    """
    if idempotency_key:
        check_res = check_idempotency(
            db,
            client_uuid=idempotency_key,
            endpoint=f"/api/invoices/{id}/dispatch",
            payload=serialize_audit_data(payload.model_dump()),
            user_id=current_user.id,
        )
        if check_res.is_replayed and check_res.cached_body:
            return DispatchResponse.model_validate(check_res.cached_body)

    resp = dispatch_invoice(db, invoice_id=id, payload=payload, current_user=current_user)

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
# 6. GET /api/invoices/{id}/pdf — Download GST Tax Invoice PDF
# ---------------------------------------------------------------------------
@router.get("/{id}/pdf", status_code=status.HTTP_200_OK)
def get_invoice_pdf_endpoint(
    id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(_invoice_readers),
):
    """Download or view Indian GST Tax Invoice PDF with dispatched FEFO batch numbers."""
    invoice_resp = get_invoice_by_id(db, id)
    if current_user.role == UserRole.SALESMAN:
        from app.models.sales import Invoice as InvModel
        inv_obj = db.get(InvModel, id)
        order_owner = inv_obj.sales_order.created_by if (inv_obj and inv_obj.sales_order) else None
        if invoice_resp.created_by != current_user.id and order_owner != current_user.id:
            raise HTTPException(status_code=403, detail="Salesmen can only download invoices for their own orders.")

    pdf_stream = generate_invoice_pdf(db, id)
    return StreamingResponse(
        pdf_stream,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"inline; filename={invoice_resp.invoice_number}.pdf"
        },
    )
